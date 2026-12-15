import os
import shutil
from pathlib import Path

# ── Windows GPU: 在导入 ctranslate2/faster_whisper 之前注册 cuDNN DLL 路径 ──
# nvidia-cudnn-cu12 把 DLL 装在 site-packages/nvidia/cudnn/bin/，
# 但 Python 不会自动把这个目录加入 DLL 搜索路径，导致 ctranslate2 找不到
# cudnn_ops64_9.dll → GPU 转写崩溃。
# 必须同时用 os.add_dll_directory 和 PATH 两种方式注册：
#   - add_dll_directory 是 Python 3.8+ 推荐方式
#   - PATH 是传统方式，ctranslate2 的 C 扩展加载 DLL 时依赖它
if os.name == "nt":
    # ctranslate2 的 CUDA 推理同时依赖 cuDNN(cudnn_ops64_9.dll)、
    # CUDA 运行时(cudart64_12.dll)、cuBLAS(cublas64_12.dll)。
    # 这三个 DLL 分别由 nvidia-cudnn-cu12 / nvidia-cuda-runtime-cu12 /
    # nvidia-cublas-cu12 提供，装在 site-packages/nvidia/<pkg>/bin/ 下，
    # Python 不会自动加入 DLL 搜索路径，必须逐个注册，否则 ctranslate2
    # 找不到 cudnn_ops64_9.dll 会直接崩溃。
    try:
        import nvidia
        _nvidia_root = nvidia.__path__[0]
        for _pkg in ("cudnn", "cuda_runtime", "cublas"):
            _pkg_path = os.path.join(_nvidia_root, _pkg)
            _bin = os.path.join(_pkg_path, "bin")
            if os.path.isdir(_bin):
                os.add_dll_directory(_bin)
                os.environ["PATH"] = _bin + os.pathsep + os.environ.get("PATH", "")
    except (ImportError, OSError):
        pass  # nvidia CUDA 包未安装，后续 GPU 加载会回退 CPU

from faster_whisper import WhisperModel

from app.decorators.timeit import timeit
from app.models.transcriber_model import TranscriptSegment, TranscriptResult
from app.transcriber.base import Transcriber
from app.transcriber.whisper_models import (
    resolve_whisper_model,
    is_local_target,
    hf_cache_dirname,
)
from app.utils.env_checker import is_cuda_available, is_torch_installed
from app.utils.logger import get_logger
from app.transcriber.whisper_local_models import get_effective_dir

from events import transcription_finished


'''
 Size of the model to use (tiny, tiny.en, base, base.en, small, small.en, distil-small.en, medium, medium.en, distil-medium.en, large-v1, large-v2, large-v3, large, distil-large-v2, distil-large-v3, large-v3-turbo, or turbo
'''
logger=get_logger(__name__)

# 历史遗留：之前用 modelscope 下载到自定义目录然后把路径传给 WhisperModel。
# 但 faster-whisper 1.1.1 的 download_model（utils.py:76）逻辑是：
# 只要 size_or_id 里含 "/" 就当 HF repo_id 处理，没有「本地目录直接返回」分支。
# 我们传 /app/models/whisper/whisper-tiny 进去 → 被当成不存在的 HF repo →
# 在线请求失败 → fallback local_files_only=True → HF cache 找不到（因为是
# modelscope 目录布局不是 HF）→ LocalEntryNotFoundError，误导说"离线模式"。
# 解法：彻底让 faster-whisper 自己处理下载——传 size name，配 download_root
# 作为 HF cache 根目录，HF_ENDPOINT 已经在 Dockerfile 里指到 hf-mirror.com，
# 国内能用。删掉 modelscope 那一套，避免布局不匹配。
class WhisperTranscriber(Transcriber):
    def __init__(
            self,
            model_size: str = "base",
            device: str = 'cpu',
            compute_type: str = None,
            cpu_threads: int = 1,
    ):
        if device == 'cpu' or device is None:
            self.device = 'cpu'
        else:
            self.device = "cuda" if self.is_cuda() else "cpu"
            if device == 'cuda' and self.device == 'cpu':
                logger.warning('没有 cuda 使用 cpu进行计算')

        self.compute_type = compute_type or ("float16" if self.device == "cuda" else "int8")
        self.model_size = model_size

        # 「本地模型目录」可在设置页配置（设置项 > WHISPER_MODEL_DIR > %APPDATA%/backend 默认），
        # 下载 / HF cache 判定都用这个目录，用户已有目录里的模型才不会被无视。
        model_dir = get_effective_dir()
        try:
            self.model = self._build_model(model_size, model_dir)
        except Exception as e:
            if self.device == "cuda":
                # Windows 本地部署常因系统缺 cuDNN 导致 GPU 加载失败，
                # 自动回退 CPU 以保证可用，而不是反复重试 GPU。
                logger.warning(f"GPU 加载 whisper-{model_size} 失败：{e}；自动回退 CPU")
                self.device = "cpu"
                self.compute_type = "int8"
                self.model = self._build_model(model_size, model_dir)
            else:
                # 自愈：损坏 / 截断 / 半成品 cache → 删掉对应 HF cache 重下一次
                logger.warning(f"加载 whisper-{model_size} 失败：{e}；清理 cache 后重新下载")
                self._purge_cache(model_dir, model_size)
                self.model = self._build_model(model_size, model_dir)

    def _build_model(self, model_size: str, model_dir: str) -> WhisperModel:
        # resolve 把模型名映射成可加载标识：内置 size→Systran repo_id、自定义映射、
        # 直通的 repo_id 或本地路径。faster-whisper 对本地目录走 os.path.isdir 分支，
        # 对 repo_id 走 download_model(cache_dir=download_root)，两者都吃 model_size_or_path。
        target = resolve_whisper_model(model_size)
        return WhisperModel(
            model_size_or_path=target,
            device=self.device,
            compute_type=self.compute_type,
            download_root=model_dir,
        )

    @staticmethod
    def _purge_cache(model_dir: str, model_size: str) -> None:
        """加载失败时清掉对应 HF cache 的 snapshot 目录，强制下次重下。

        关键：本地路径模型**绝不删**——那是用户自己的文件，删了就是数据丢失；
        只清 HF cache 布局 <model_dir>/models--{org}--{name}/（含历史 modelscope 目录）。
        """
        try:
            target = resolve_whisper_model(model_size)
        except Exception:
            target = model_size
        if is_local_target(target):
            logger.warning(
                f"模型 {model_size} 指向本地路径 {target}，加载失败不清理用户文件，请检查该目录是否完整"
            )
            return
        candidates = [
            Path(model_dir) / hf_cache_dirname(target),       # HF cache: models--org--name
            Path(model_dir) / f"whisper-{model_size}",        # 历史 modelscope 目录，顺手清掉
        ]
        for path in candidates:
            if path.exists():
                logger.info(f"清理损坏 cache: {path}")
                shutil.rmtree(path, ignore_errors=True)
    @staticmethod
    def is_torch_installed() -> bool:
        try:
            import torch
            return True
        except ImportError:
            return False

    @staticmethod
    def is_cuda() -> bool:
        try:
            if is_cuda_available():
                logger.info(" CUDA 可用，使用 GPU")
                return True
            elif is_torch_installed():
                logger.warning(" 只装了 torch，但没有 CUDA，用 CPU")
                return False
            else:
                logger.warning(" 还没有安装 torch，请先安装")
                return False

        except ImportError:
            return False

    @timeit
    def transcript(self, file_path: str, on_progress=None) -> TranscriptResult:
        """转写音频，支持进度回调。

        :param file_path: 音频文件路径
        :param on_progress: 可选回调，签名 (percent: int, current_sec: float, total_sec: float)
                            percent 为 0-100 的整数。仅在百分比变化时调用，避免刷屏。
        """
        try:

            segments_raw, info = self.model.transcribe(file_path)
            duration = getattr(info, "duration", 0) or 0

            segments = []
            full_text = ""
            last_pct = -1

            for seg in segments_raw:
                text = seg.text.strip()
                full_text += text + " "
                segments.append(TranscriptSegment(
                    start=seg.start,
                    end=seg.end,
                    text=text
                ))

                # 进度回调：按「已转录时长 / 音频总时长」估算百分比
                if on_progress and duration > 0:
                    pct = max(0, min(100, int((seg.end or 0) / duration * 100)))
                    if pct != last_pct:
                        last_pct = pct
                        try:
                            on_progress(pct, seg.end or 0, duration)
                        except TypeError:
                            # 兼容只接受 percent 的回调
                            on_progress(pct)
                        except Exception as e:
                            logger.debug(f"转写进度回调异常（忽略）：{e}")

            result= TranscriptResult(
                language=info.language,
                full_text=full_text.strip(),
                segments=segments,
                raw=info
            )
            self.on_finish(file_path, result)
            return result
        except Exception as e:
            logger.error(f"转写失败：{e}")
            raise


    def on_finish(self,video_path:str,result: TranscriptResult)->None:
        logger.info("转写完成")
        transcription_finished.send({
            "file_path": video_path,
        })

