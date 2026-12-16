"""分层摘要各阶段提示词。

所有提示词都显式要求「不要输出时间戳」——时间由 assembler 按章节区间回填。
"""

from __future__ import annotations

import json
from typing import Iterable

from app.gpt.prompt import NOTE_DEPTH_MODIFIERS
from app.services.long_video.quality import QualityProfile
from app.services.long_video.text_utils import truncate
from app.services.long_video.types import ChapterCard, ChapterOutline, Thread

# 提示词版本：进入 compose 缓存键，改动提示词时递增即可让旧合成缓存失效
PROMPT_VERSION = "long-video-p1-v1"

# 合并/成稿前置文案阶段只带共享规则与深度修饰，不带类型骨架，避免结构漂移。
# 类型骨架由 assembler 在程序侧统一组装。
LONG_VIDEO_SHARED_RULES = (
    "只使用章节要点卡与转写中出现的信息，不发明事实、数字、结论或引文；"
    "保留关键术语、数字、限定条件与因果链；"
    "使用中文，专有名词、技术术语、品牌与人名保留英文；"
    "只输出严格 JSON，不要 Markdown 代码块。"
)

_CARD_DETAIL_RULES = {
    "compact": (
        "points 3~5 条；evidence 1~3 条；terms 与 numbers 只保留最关键的 3~5 项。"
    ),
    "standard": (
        "points 4~8 条；evidence 2~4 条；terms 与 numbers 尽量齐全（各 4~8 项）。"
    ),
    "rich": (
        "points 6~12 条；evidence 3~6 条；terms 与 numbers 宁多勿少（各 6~15 项），"
        "所有例子、数据、反例、限定条件都要保留。"
    ),
}

_NO_TIMESTAMP_RULE = (
    "【硬性规则】不要在任何字段中写时间戳、时间区间或 *Content-[mm:ss] / *Screenshot-[mm:ss] 标记。"
    "时间信息由程序按章节区间统一回填；你只负责内容。"
)


def card_messages(
    video_title: str,
    outline: ChapterOutline,
    chapter_text: str,
    profile: QualityProfile,
    part_index: int = 1,
    part_total: int = 1,
) -> list[dict[str, str]]:
    detail = _CARD_DETAIL_RULES.get(profile.card_detail, _CARD_DETAIL_RULES["standard"])
    part_hint = ""
    if part_total > 1:
        part_hint = f"\n注意：本章内容较长，这是第 {part_index}/{part_total} 个分片，只提取本分片的信息。"

    system = (
        "你是长视频笔记的章节分析员。请把一章的转写内容提炼成结构化要点卡，"
        "供后续归并主线与组装成稿使用。只输出严格 JSON，不要 Markdown 代码块，不要解释。"
    )
    user = f"""视频标题：{video_title}
章节序号：{outline.index}
章节标题：{outline.title}
章节主旨提示：{outline.gist or "（无）"}
章节专有名词提示：{"、".join(outline.terms) if outline.terms else "（无）"}

请输出以下 JSON 结构：
{{
  "points": ["本章核心论点，一条一个完整句子"],
  "evidence": ["支撑论点的事实、例子、实验、步骤或数据"],
  "conclusion": "本章结论，一句话",
  "open_questions": ["尚未展开或需要确认的问题"],
  "terms": [{{"term": "专有名词/术语", "meaning": "在本章中的含义"}}],
  "numbers": [{{"value": "关键数字", "context": "这个数字说明了什么"}}]
}}

要求：
1. {detail}
2. 宁多勿少：原文出现的重要细节、限定条件、步骤、反例都要保留；不要只写空泛概括。
3. 只基于给定转写内容，不发明原文没有的事实；不确定的内容放进 open_questions。
4. {_NO_TIMESTAMP_RULE}
5. 使用中文；专有名词、技术术语、品牌与人名保留英文。
{part_hint}

本章转写内容：
---
{chapter_text}
---
"""
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def _compact_card(card: ChapterCard) -> dict:
    return {
        "index": card.index,
        "title": card.title,
        "conclusion": truncate(card.conclusion, 160),
        "points": [truncate(point, 120) for point in card.points[:4]],
        "terms": [item.get("term", "") for item in card.terms[:6]],
        "status": card.status,
    }


def _compact_cards(cards: Iterable[ChapterCard]) -> list[dict]:
    return [_compact_card(card) for card in cards]


def threads_messages(video_title: str, cards: list[ChapterCard]) -> list[dict[str, str]]:
    payload = json.dumps(_compact_cards(cards), ensure_ascii=False, indent=2)
    system = (
        "你是长视频笔记的主编。请把各章节要点卡归并成 3~7 条贯穿全片的逻辑主线，"
        "只输出严格 JSON，不要 Markdown 代码块。"
    )
    user = f"""视频标题：{video_title}

章节要点卡：
{payload}

请输出：
{{
  "threads": [
    {{
      "title": "主线标题",
      "summary": "这条主线讲了什么、如何演进、结论是什么",
      "chapters": [1, 2, 3]
    }}
  ]
}}

要求：
1. 主线数量必须在 3~7 条之间，按逻辑递进排序，不要按章节顺序简单切块。
2. 每条主线至少关联一个章节号，章节号必须来自上面出现过的 index。
3. 合并重复观点，但不要丢掉不同章节之间的因果、对比或转折关系。
4. {_NO_TIMESTAMP_RULE}
5. 使用中文；专有名词保留英文。
"""
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def compose_messages(
    video_title: str,
    cards: list[ChapterCard],
    threads: list[Thread],
    note_depth: str = "standard",
) -> list[dict[str, str]]:
    payload = json.dumps(
        {
            "chapters": _compact_cards(cards),
            "threads": [thread.to_dict() for thread in threads],
        },
        ensure_ascii=False,
        indent=2,
    )
    depth_modifier = NOTE_DEPTH_MODIFIERS.get(note_depth) or NOTE_DEPTH_MODIFIERS["standard"]
    system = (
        "你是长视频笔记的主编。请基于章节要点卡与全局主线，写出成稿前置的全局文案，"
        "只输出严格 JSON，不要 Markdown 代码块。"
    )
    user = f"""视频标题：{video_title}

素材：
{payload}

请输出：
{{
  "one_line_conclusion": "一句话结论，不超过 60 字",
  "highlights": ["本期看点，3~6 条，每条一个完整句子"],
  "actions": ["看完视频后可以直接执行的动作，3~8 条，每条以动词开头"]
}}

要求：
1. 一句话结论要给出明确判断，不要写“本期介绍了……”这种空话。
2. 看点覆盖全片最重要的信息，避免只复述第一章。
3. 可执行清单必须是具体动作，不要写“继续学习”这类空泛建议。
4. {_NO_TIMESTAMP_RULE}
5. {LONG_VIDEO_SHARED_RULES}
6. 全局文案的篇幅与信息密度遵循下面的深度要求（不要输出类型骨架或章节标题）：
{depth_modifier}
"""
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def body_messages(
    video_title: str,
    outline: ChapterOutline,
    card: ChapterCard,
    profile: QualityProfile,
) -> list[dict[str, str]]:
    detail = {
        "compact": "控制在 120~180 字。",
        "standard": "控制在 180~300 字。",
        "rich": "控制在 300~500 字，重要细节不要省略。",
    }.get(profile.card_detail, "控制在 180~300 字。")
    payload = json.dumps(card.to_dict(), ensure_ascii=False, indent=2)
    system = (
        "你是长视频笔记的撰稿人。请把单章要点卡写成连贯的正文段落，"
        "只输出正文 Markdown，不要输出章节标题、不要输出代码块。"
    )
    user = f"""视频标题：{video_title}
章节序号：{outline.index}
章节标题：{outline.title}

章节要点卡：
{payload}

写作要求：
1. {detail}
2. 用连贯段落讲清论点、证据与结论，不要写成字段罗列。
3. 保留关键术语、数字和限定条件；不要发明要点卡之外的事实。
4. {_NO_TIMESTAMP_RULE}不要写“本章”“如上所述”等依赖排版的指代。
5. 使用中文；专有名词保留英文。
"""
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]
