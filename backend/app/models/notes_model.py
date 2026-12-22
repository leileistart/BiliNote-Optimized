from dataclasses import dataclass
from typing import Optional

from app.models.audio_model import AudioDownloadResult
from app.models.transcriber_model import TranscriptResult


@dataclass
class NoteResult:
    markdown: str                  # GPT 总结的 Markdown 内容
    transcript: TranscriptResult                # Whisper 转写结果
    audio_meta: AudioDownloadResult  # 音频下载的元信息（title、duration、封面等）
    # 书面原文（去口水后的逐字稿）：{schema,status,markdown,file,ratio,qa,...}
    # 旧客户端不读这个字段，新增不影响既有契约
    verbatim: Optional[dict] = None
