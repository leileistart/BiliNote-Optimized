"""长视频分层摘要流水线。

模块边界：
  types      数据结构（提纲、要点卡、主线、成稿结果）
  quality    质量档位（省钱 / 标准 / 精细）与模型解析
  text_utils 时间戳格式化、清洗、术语/数字抽取
  planner    按时间、话题、停顿切章并校验时间轴覆盖
  structured 结构化 JSON 解析、归一化、失败标注
  validation 单章摘要有效性校验（最小长度 / 关键实体 / 空话识别）
  prompts    各阶段提示词
  budget     按请求字节预算切分长文本（复用 RequestChunker）
  artifacts  任务 artifacts 目录读写（断点续跑 / 工作台复用）
  assembler  固定七段式组装，时间戳由程序回填
  llm        GPT 实例到纯文本补全的适配器
  pipeline   端到端编排、缓存续跑、只重跑失败章节、分块流式推送
"""

from app.services.long_video.quality import get_quality_profile, normalize_quality_tier
from app.services.long_video.types import (
    ChapterCard,
    ChapterOutline,
    ComposeResult,
    OutlinePlan,
    PipelineResult,
    QualityTier,
    Thread,
)

__all__ = [
    "ChapterCard",
    "ChapterOutline",
    "ComposeResult",
    "OutlinePlan",
    "PipelineResult",
    "QualityTier",
    "Thread",
    "get_quality_profile",
    "normalize_quality_tier",
]
