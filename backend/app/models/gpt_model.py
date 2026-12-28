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
    # 笔记类型 / 深度（P0）：7 种类型 × 3 档深度；为空时走旧 style 映射路径。
    # 注意与下面的 note_type（内容形态 video/audio/images）区分，两条线同名不同义，
    # 合并时把「笔记类型」统一收敛到 note_style_type。
    note_style_type: Optional[str] = None
    note_depth: Optional[str] = None
    extras: Optional[str] = None
    _format: Optional[list] = None
    video_img_urls:  Optional[list] = None
    checkpoint_key: Optional[str] = None
    # 内容形态：video / audio / images。传给 Prompt，避免图文/播客笔记被写成
    # 「本视频讲述了…」这种错位表述。
    note_type: Optional[str] = None
    # 图文笔记的配图地址（与 video_img_urls 区分：后者是视频网格缩略图）
    images: Optional[List[str]] = None
    # 统一链路：走薄提示词 + 结构自适应，跳过 7 类型 × 3 深度的旧拼装
    unified: bool = False

