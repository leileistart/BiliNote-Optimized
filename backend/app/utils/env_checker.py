import logging

logger = logging.getLogger(__name__)


def is_cuda_available() -> bool:
    # faster-whisper 真正用于推理的引擎是 ctranslate2，优先用它直接探测 GPU。
    # 这样即使环境里只装了 CPU 版 torch（如 torch+Xcpu），也能正确启用显卡转写，
    # 且无需额外安装庞大的 CUDA 版 torch，避免依赖冲突。
    try:
        import ctranslate2
        if ctranslate2.get_cuda_device_count() > 0:
            return True
    except Exception as e:
        logger.debug(f"ctranslate2 CUDA 探测失败，回退 torch 探测: {e}")
    # 兜底：用 torch 探测（兼容仅装了 CUDA 版 torch 的环境）
    try:
        import torch
        return torch.cuda.is_available()
    except ImportError:
        return False
def is_torch_installed() -> bool:
    try:
        import torch
        return True
    except ImportError:
        return False
