from dataclasses import dataclass
from typing import List, Union, Optional

from app.models.transcriber_model import TranscriptSegment


@dataclass
class GPTSource:
    segment: Union[List[TranscriptSegment], List]
    title: str
    tags:str
    screenshot: Optional[bool] = False
    link: Optional[bool] = False
    style: Optional[str] = None
    extras: Optional[str] = None
    _format: Optional[list] = None
    video_img_urls:  Optional[list] = None
    checkpoint_key: Optional[str] = None
    # 内容形态：video / audio / images。传给 Prompt，避免图文/播客笔记被写成
    # 「本视频讲述了…」这种错位表述。
    note_type: Optional[str] = None
    # 图文笔记的配图地址（与 video_img_urls 区分：后者是视频网格缩略图）
    images: Optional[List[str]] = None

