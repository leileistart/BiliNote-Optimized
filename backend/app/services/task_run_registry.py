"""任务级执行租约（进程内）。

目的：同一个 task_id 同时只允许一个执行实例。重复提交 / 并发重试时，
后到的实例拿不到租约，直接跳过，避免重复调 LLM、重复下载、重复计费。

租约同时充当「运行代次」：
- 旧实例持有的 token 在租约释放并被新实例接管后，`is_current` 返回 False，
  这样即使旧线程之后才醒来，也不能再覆盖状态文件 / 数据库里的新状态。

只覆盖单进程部署（本项目默认 uvicorn 单 worker）；多 worker 部署需要换成
文件锁 / 数据库行锁。
"""
import threading
import uuid
from typing import Optional


class TaskRunRegistry:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._owners: dict[str, str] = {}

    def try_acquire(self, task_id: str) -> Optional[str]:
        """尝试取得任务执行权，成功返回 token，已被占用返回 None。"""
        if not task_id:
            return None
        with self._lock:
            if task_id in self._owners:
                return None
            token = uuid.uuid4().hex
            self._owners[task_id] = token
            return token

    def is_current(self, task_id: str, token: Optional[str]) -> bool:
        """token 是否仍是该任务当前执行实例。

        token 为空表示调用方没有启用租约（单测 / 内部直接调用），不做限制。
        """
        if not token:
            return True
        if not task_id:
            return False
        with self._lock:
            return self._owners.get(task_id) == token

    def is_running(self, task_id: str) -> bool:
        with self._lock:
            return bool(task_id and task_id in self._owners)

    def release(self, task_id: str, token: Optional[str]) -> None:
        if not task_id:
            return
        with self._lock:
            if self._owners.get(task_id) == token:
                self._owners.pop(task_id, None)

    def reset(self) -> None:
        """测试用：清空所有租约。"""
        with self._lock:
            self._owners.clear()


task_run_registry = TaskRunRegistry()
