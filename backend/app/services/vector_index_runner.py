"""向量索引子进程执行器（不依赖 chromadb，可安全在任意进程 import）。

背景（2026-12-31 faulthandler 取证）：主进程内 chromadb 默认 ONNX embedding
（onnxruntime）与下载器链路已加载的原生 DLL 冲突，笔记生成成功后
collection.add 首次加载 onnxruntime 时整个后端段错误。裸子进程同路径实测
正常 → 索引一律子进程隔离。try/except 接不住原生崩溃，所以必须进程隔离。

注意：本模块刻意不在顶层 import chromadb / vector_store —— pytest 进程
提前加载 chromadb 原生库会污染后续测试（DLL 冲突同类问题）。
"""
import os
import subprocess
import sys

from app.utils.logger import get_logger

logger = get_logger(__name__)

# 子进程索引超时：索引本身很快（embedding 几十 chunk），300s 足够容错慢盘
_INDEX_SUBPROCESS_TIMEOUT = 300


def index_task_safe(task_id: str) -> bool:
    """在子进程里建立向量索引（隔离 onnxruntime 原生崩溃）。

    - 非 frozen（源码运行）：python -m app.services.vector_index_worker
    - frozen（打包运行）：`-m` 语义不可用，退回进程内执行（打包环境下
      DLL 组合不同，冲突未复现；如仍崩溃再单独处理）
    返回 True=索引完成；False=失败或崩溃（不影响笔记生成）。
    """
    if getattr(sys, "frozen", False):
        try:
            from app.services.vector_store import VectorStoreManager

            VectorStoreManager().index_task(task_id)
            return True
        except Exception as e:
            logger.warning(f"向量索引失败（不影响笔记）: {e}")
            return False

    # 本文件位于 backend/app/services/ → 上跳两级到 backend 根（保证 -m 找得到 app 包）
    backend_root = os.path.abspath(os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "..", ".."))
    cmd = [sys.executable, "-m", "app.services.vector_index_worker", task_id]
    try:
        proc = subprocess.run(
            cmd,
            cwd=backend_root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=_INDEX_SUBPROCESS_TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        logger.warning(f"向量索引子进程超时（{_INDEX_SUBPROCESS_TIMEOUT}s）: task_id={task_id}")
        return False
    except Exception as e:
        logger.warning(f"向量索引子进程启动失败（不影响笔记）: {e}")
        return False

    if proc.returncode != 0:
        # 段错误 / 任何异常：把子进程输出尾巴写进日志便于排查，笔记流程不受影响
        tail = ((proc.stderr or "") + (proc.stdout or "")).strip()[-500:]
        logger.warning(
            f"向量索引子进程异常退出 (task_id={task_id}, returncode={proc.returncode})：{tail}"
        )
        return False

    logger.info(f"向量索引完成（子进程）: task_id={task_id}")
    return True
