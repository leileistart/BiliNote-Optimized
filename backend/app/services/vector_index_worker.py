"""向量索引子进程 worker。

背景（2026-12-31 实机取证）：在主进程内跑 chromadb 默认 ONNX embedding
（onnxruntime）与下载器链路加载的原生 DLL 冲突，笔记生成成功后
collection.add 首次加载 onnxruntime 时整个后端段错误（faulthandler 取证：
崩溃栈正落在 onnx_mini_lm_l6_v2.__init__ 的 import 上）。
裸子进程实测同一加载路径完全正常 → 把索引挪进子进程隔离：
子进程崩了只死 worker，笔记主流程无恙（主进程 try/except 接不住原生崩溃，
所以必须用进程隔离，而不是包一层异常处理）。
"""
import sys


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: python -m app.services.vector_index_worker <task_id>", file=sys.stderr)
        return 2
    task_id = sys.argv[1]
    from app.services.vector_store import VectorStoreManager

    VectorStoreManager().index_task(task_id)
    return 0


if __name__ == "__main__":
    sys.exit(main())
