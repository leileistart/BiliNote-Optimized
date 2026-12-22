"""任务事件总线：基于内存的发布订阅通道，供 SSE 实时把任务进展推给前端。

为什么要这一层：
  - 任务在 BackgroundTasks 的后台线程里同步跑，SSE 端点在另一个线程，
    两边需要一个跨线程通道传递增量数据。
  - 这条通道**纯内存、不碰磁盘**：实时推送走它，落盘由 note.py 单独节流处理
    （append 模式，默认每 2 秒一次），两者解耦，所以护盘不影响流畅度。

设计要点：
  - 每个 task_id 一个队列，任务结束（finish）后延迟回收，避免内存泄漏
  - 队列有上限，满了丢弃最旧的，防止任务卡死时内存无限增长
  - 全程加锁，发布方（任务线程）和订阅方（SSE 线程）可并发访问

事件类型：
  - chunk : 流式笔记片段 {"text": "..."}
  - status: 任务状态快照（与 /task_status 返回的 payload 结构一致）
  - end   : 任务结束信号，前端收到后应关闭连接并拉取最终结果
"""

import queue
import threading
import time
from typing import Any, Dict, Iterator, Optional

from app.utils.logger import get_logger

logger = get_logger(__name__)

EVENT_CHUNK = "chunk"
EVENT_STATUS = "status"
EVENT_END = "end"

# 单个任务队列最多缓存多少条事件。
# 流式场景下 chunk 会被前端快速消费，正常不会积压；设上限是防止前端断连后
# 后台仍在狂推导致内存无限增长（满则丢弃最旧的，宁可丢事件也不 OOM）。
_MAX_QUEUE_SIZE = 500

# 任务结束后保留通道多久再回收（秒）。
# 留一段窗口是为了让晚连上来的 SSE 还能收到 end 信号，不至于一直挂着。
_FINISHED_TTL_SECONDS = 60

# 通道最大存活时间（秒），兜底清理，防止 finish() 没被调用时永久泄漏
_CHANNEL_TTL_SECONDS = 3600


class _TaskChannel:
    """单个任务的事件通道。"""

    def __init__(self, task_id: str):
        self.task_id = task_id
        self.q: "queue.Queue" = queue.Queue(maxsize=_MAX_QUEUE_SIZE)
        self.finished = False
        self.finished_at: Optional[float] = None
        self.created_at = time.time()
        self.last_active = time.time()


class TaskEventBus:
    """进程内的任务事件总线（全类方法，无需实例化）。"""

    _channels: Dict[str, _TaskChannel] = {}
    _lock = threading.Lock()

    @classmethod
    def _get_or_create(cls, task_id: str) -> _TaskChannel:
        with cls._lock:
            ch = cls._channels.get(task_id)
            if ch is None:
                ch = _TaskChannel(task_id)
                cls._channels[task_id] = ch
                logger.debug(f"[event_bus] 创建通道 task_id={task_id}")
            ch.last_active = time.time()
            return ch

    @classmethod
    def publish(cls, task_id: str, event_type: str, data: Any = None) -> None:
        """发布一条事件。队列满时丢弃最旧的一条，保证不会阻塞任务线程。"""
        if not task_id:
            return
        ch = cls._get_or_create(task_id)
        payload = {
            "type": event_type,
            "task_id": task_id,
            "data": data,
            "ts": time.time(),
        }
        try:
            ch.q.put_nowait(payload)
        except queue.Full:
            try:
                ch.q.get_nowait()  # 丢掉最旧的，腾位置
            except queue.Empty:
                pass
            try:
                ch.q.put_nowait(payload)
            except queue.Full:
                logger.warning(f"[event_bus] 事件丢弃 task_id={task_id} type={event_type}")

    @classmethod
    def publish_chunk(cls, task_id: str, text: str) -> None:
        """发布一段流式笔记文字。"""
        if text:
            cls.publish(task_id, EVENT_CHUNK, {"text": text})

    @classmethod
    def publish_status(cls, task_id: str, payload: dict) -> None:
        """发布一次任务状态快照（结构与 /task_status 的 data 一致）。"""
        cls.publish(task_id, EVENT_STATUS, payload)

    @classmethod
    def finish(cls, task_id: str, status: str = "SUCCESS") -> None:
        """标记任务结束：推一条 end 事件，订阅方收到后退出循环。"""
        if not task_id:
            return
        ch = cls._get_or_create(task_id)
        ch.finished = True
        ch.finished_at = time.time()
        cls.publish(task_id, EVENT_END, {"status": status})
        logger.info(f"[event_bus] 任务结束 task_id={task_id} status={status}")

    @classmethod
    def is_finished(cls, task_id: str) -> bool:
        with cls._lock:
            ch = cls._channels.get(task_id)
            return bool(ch and ch.finished)

    @classmethod
    def subscribe(
        cls,
        task_id: str,
        idle_timeout: float = 1.0,
        max_duration: float = 3600.0,
    ) -> Iterator[dict]:
        """订阅某任务的事件流（生成器），供 SSE 端点逐条 yield。

        :param idle_timeout: 每次阻塞等待队列的最长时间（秒），
            到点没数据就检查一下任务是否已结束，避免永久卡住
        :param max_duration: 单条连接的最长存活时间（秒），兜底防挂死
        :return: 事件字典生成器
        """
        ch = cls._get_or_create(task_id)
        deadline = time.time() + max_duration
        last_ping = time.time()
        ping_interval = 15.0
        logger.info(f"[event_bus] SSE 订阅开始 task_id={task_id}")

        try:
            while True:
                if time.time() > deadline:
                    logger.info(f"[event_bus] 订阅超时退出 task_id={task_id}")
                    return

                try:
                    item = ch.q.get(timeout=idle_timeout)
                except queue.Empty:
                    # 队列空：如果任务已结束且没有残留事件，补一条 end 再退出。
                    # 补发很关键——否则 SSE 连接会"静默关闭"，浏览器 EventSource
                    # 会当成异常断线并自动重连，陷入无限重连循环。
                    if ch.finished and ch.q.empty():
                        logger.info(f"[event_bus] 任务已结束，订阅退出 task_id={task_id}")
                        yield {
                            "type": EVENT_END,
                            "task_id": task_id,
                            "data": {"status": "SUCCESS"},
                            "ts": time.time(),
                        }
                        return
                    # 空闲期发心跳，避免浏览器/代理把长时间无数据的连接掐断
                    if time.time() - last_ping >= ping_interval:
                        last_ping = time.time()
                        yield {"type": "ping", "task_id": task_id, "data": None, "ts": time.time()}
                    continue

                if item.get("type") == EVENT_END:
                    yield item
                    return

                yield item
        finally:
            ch.last_active = time.time()
            logger.info(f"[event_bus] SSE 订阅结束 task_id={task_id}")
            cls._maybe_cleanup(task_id)

    @classmethod
    def _maybe_cleanup(cls, task_id: str) -> None:
        """订阅结束时顺带做一次清理：回收已结束超过 TTL 的通道。"""
        with cls._lock:
            ch = cls._channels.get(task_id)
            if ch is None:
                return
            now = time.time()
            should_drop = False
            if ch.finished and ch.finished_at and (now - ch.finished_at) > _FINISHED_TTL_SECONDS:
                should_drop = True
            elif (now - ch.created_at) > _CHANNEL_TTL_SECONDS:
                should_drop = True

            if should_drop:
                cls._channels.pop(task_id, None)
                logger.debug(f"[event_bus] 回收通道 task_id={task_id}")

    @classmethod
    def cleanup_stale(cls) -> int:
        """清理所有过期通道，返回清理数量。可由定时任务调用。"""
        with cls._lock:
            now = time.time()
            stale = []
            for tid, ch in cls._channels.items():
                if ch.finished and ch.finished_at and (now - ch.finished_at) > _FINISHED_TTL_SECONDS:
                    stale.append(tid)
                elif (now - ch.last_active) > _CHANNEL_TTL_SECONDS:
                    stale.append(tid)
            for tid in stale:
                cls._channels.pop(tid, None)
        if stale:
            logger.info(f"[event_bus] 清理过期通道 {len(stale)} 个")
        return len(stale)
