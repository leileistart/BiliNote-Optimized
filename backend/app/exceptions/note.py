# exceptions.py
from app.enmus.error_code import TaskErrorCode
from app.enmus.exception import ProviderErrorEnum


class NoteError(Exception):
    def __init__(self, message: str,code: ProviderErrorEnum) -> None:
        super().__init__(message)
        self.code=code
        self.message = message


class AudioEngineLimitError(Exception):
    """音频超出当前转写引擎上限（如 Groq 单文件 18MB）。

    task_error_code 会被 NoteGenerator._classify_exception 直接采用，
    前端据此展示「改用本地 Whisper / 必剪」的建议。
    """

    def __init__(self, message: str,
                 task_error_code: TaskErrorCode = TaskErrorCode.AUDIO_TOO_LONG_FOR_ENGINE) -> None:
        super().__init__(message)
        self.message = message
        self.task_error_code = task_error_code
