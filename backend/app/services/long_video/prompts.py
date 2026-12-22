"""分层摘要各阶段提示词。

除章节卡 quotes.ts 外，提示词都要求不要输出时间戳——时间由 assembler 按章节区间回填。
"""

from __future__ import annotations

import json
import math
import re
from typing import Iterable, NamedTuple, Optional

from app.gpt.prompt import NOTE_DEPTH_MODIFIERS
from app.services.long_video.quality import QualityProfile
from app.services.long_video.text_utils import format_timestamp, truncate
from app.services.long_video.types import ChapterCard, ChapterOutline, Thread

# 提示词版本：进入 compose 缓存键，改动提示词时递增即可让旧合成缓存失效
PROMPT_VERSION = "long-video-p1-v4"

# 禁用清单：真实产物里这几种「引文框架」各重复 10~15 次、共 118 处（约占正文 24%）。
# 它们不是代码模板拼出来的，而是模型为了把每条素材都塞进正文形成的句式惯性，
# 因此只能在提示词里明确禁用，并由 validation.detect_template_sentences 兜底检测。
FORBIDDEN_TEMPLATE_FRAMES: tuple[str, ...] = (
    "他的原话是「…」",
    "这里他用的说法是「…」",
    "这一段他还提到「…」",
    "这一节还有一句值得留下来：",
    "往下他提到",
    "他顺手补了",
    "同一处他说",
    "他在这里强调",
    "再往后是",
    "他留给这一段的一句是",
    "另外还有",
    "再补一处：",
)

FORBIDDEN_STYLE_RULES = (
    "【禁用清单】以下句式一律不许出现，换名字复用同一句式也算："
    + "、".join(FORBIDDEN_TEMPLATE_FRAMES)
    + "。一段最多引 1 处，引号内必须是原文里完整的一句话（截到句号/问号/逗号收口），"
    "不得只截半句，也不得为了塞引文而给每条素材配一句框架。"
    "表格行、清单项只写该行字段本身，不许把正文句式或引文框架粘在行尾；"
    "章节导航与章标题由程序生成，正文里不要自己写导航行、编号或时间区间。"
)

# 合并/成稿前置文案阶段只带共享规则与深度修饰，不带类型骨架，避免结构漂移。
# 类型骨架由 assembler 在程序侧统一组装。
LONG_VIDEO_SHARED_RULES = (
    "只使用章节要点卡与转写中出现的信息，不发明事实、数字、结论或引文；"
    "保留关键术语、数字、限定条件与因果链；"
    "同一人、同一产品名全篇只用一种写法，不同含义但同名的数字必须加限定语区分；"
    "不得用已经写过的数字、例子或原句加长篇幅，任意两段连续 20 个字相同即视为重复；"
    "使用中文，专有名词、技术术语、品牌与人名保留英文；"
    "只输出严格 JSON，不要 Markdown 代码块。"
)

_CARD_DETAIL_RULES = {
    "compact": (
        "卡片侧重覆盖：points 覆盖本章主要论点 3~5 条，evidence 1~3 条，"
        "terms 与 numbers 只收关键项。"
    ),
    "standard": (
        "卡片侧重覆盖：points 覆盖本章论点 4~8 条，evidence 2~4 条，"
        "terms 与 numbers 尽量齐全。"
    ),
    "rich": (
        "卡片侧重覆盖：points 尽量覆盖本章全部论点（宁多勿少，不设固定条数），"
        "evidence、terms、numbers 有多少收多少，例子、数据、反例、限定条件都保留。"
    ),
}

# 卡片是素材库、正文是成品：多收不等于全写
_CARD_VS_BODY_RULE = (
    "卡片是素材库，正文是成品：多收不等于全写。正文只保留 1 个论点、最多 3 条支撑，"
    "卡片里的其余条目作为候选素材，由成稿阶段取舍。"
)

# quotes.ts 是唯一允许模型写时间的地方：它必须取该句所在转写分段的起始时间。
_NO_TIMESTAMP_RULE = (
    "【硬性规则】除 quotes.ts 外，不要在任何字段中写时间戳、时间区间或 "
    "*Content-[mm:ss] / *Screenshot-[mm:ss] 标记。quotes.ts 只能取「可用时间码」里出现过的值。"
    "章节标题与章节时间由程序按提纲统一回填；你只负责内容。"
)


def _chapter_minutes(outline: ChapterOutline) -> float:
    """章节时长（分钟），最少 0.1 分钟，避免除零。"""
    return max(0.1, round((float(outline.end) - float(outline.start)) / 60.0, 2))


def _depth_word_range(note_depth: Optional[str]) -> tuple[int, int]:
    """从深度修饰里读「基准」正文字数区间（基准时长以内不放大）。"""
    modifier = NOTE_DEPTH_MODIFIERS.get(note_depth or "") or NOTE_DEPTH_MODIFIERS["standard"]
    match = re.search(r"正文\s*(\d+)\s*~\s*(\d+)\s*字", modifier)
    if not match:
        return (800, 1800)
    return (int(match.group(1)), int(match.group(2)))


# 基准时长：一集演讲 / 播客的常见长度。不超过它就不放大，避免短片被灌水。
REFERENCE_DURATION_SECONDS = 16 * 60
# 放大上限：再长的视频也不超过 3 倍，保证单章仍然可读
MAX_DURATION_SCALE = 3.0


def duration_scale(total_seconds: float) -> float:
    """时长放大系数：按「面积定律」取时长的平方根，超过基准时长才放大。

    - 3 / 16 分钟这类短片：系数 1.0，不吃放大，避免靠注水凑篇幅；
    - 90 分钟长访谈：sqrt(5400/960) ≈ 2.37，整篇上限从 4000 抬到约 9500，
      每章按占比仍能拿到数百字，而不是被固定区间压成两百字；
    - 上限 3 倍：内容量增长慢于时长，继续线性放大会变成复述。
    """
    total = float(total_seconds or 0)
    if total <= REFERENCE_DURATION_SECONDS:
        return 1.0
    return min(MAX_DURATION_SCALE, math.sqrt(total / REFERENCE_DURATION_SECONDS))


class ChapterBudget(NamedTuple):
    """单章篇幅预算：low/high 为按占比与时长放大后的字数区间。"""

    low: int
    high: int
    share: float  # 该章时长占全片比例
    scale: float  # 时长放大系数（短片恒为 1.0）


def chapter_length_budget(
    chapter_seconds: float,
    total_seconds: float,
    note_depth: Optional[str],
) -> ChapterBudget:
    """按「章节时长占比 × 时长放大系数」分配单章篇幅。

    档位区间只作基准：整篇篇幅由章节配额累加而成，长视频随总时长放大上限，
    短片保持基准不放大，因此同一套规则对 3 / 16 / 90 分钟都成立。
    """
    total = float(total_seconds or 0)
    share = 1.0
    if total > 0:
        share = max(0.0, min(1.0, float(chapter_seconds) / total))
    low, high = _depth_word_range(note_depth)
    scale = duration_scale(total)
    return ChapterBudget(
        low=max(1, int(round(low * scale * share))),
        high=max(1, int(round(high * scale * share))),
        share=share,
        scale=scale,
    )


def chapter_timecodes(outline: ChapterOutline, segments: Optional[Iterable]) -> list[str]:
    """本章可用时间码：该章每个转写分段的起始时间（去重保序）。"""
    values: list[str] = []
    if not segments:
        return values
    for segment in segments:
        start = (
            float(segment.get("start", 0) or 0)
            if isinstance(segment, dict)
            else float(getattr(segment, "start", 0) or 0)
        )
        if float(outline.start) - 0.01 <= start < float(outline.end) - 0.01:
            stamp = format_timestamp(start)
            if stamp not in values:
                values.append(stamp)
    return values


def card_messages(
    video_title: str,
    outline: ChapterOutline,
    chapter_text: str,
    profile: QualityProfile,
    part_index: int = 1,
    part_total: int = 1,
    timecodes: Optional[list[str]] = None,
    prev_title: str = "",
    screenshot_quota: int = 0,
) -> list[dict[str, str]]:
    detail = _CARD_DETAIL_RULES.get(profile.card_detail, _CARD_DETAIL_RULES["standard"])
    part_hint = ""
    if part_total > 1:
        part_hint = f"\n注意：本章内容较长，这是第 {part_index}/{part_total} 个分片，只提取本分片的信息。"
    timecode_text = "、".join(timecodes or []) or "（无）"
    minutes = _chapter_minutes(outline)
    visual_limit = max(0, int(screenshot_quota or 0))
    visual_field = ""
    visual_rule = ""
    chinese_rule_no = 9
    if visual_limit > 0:
        visual_field = ',\n  "visuals": [{"ts": "00:41", "description": "这一时刻画面里的 PPT / 板书 / 界面 / 图表内容"}]'
        visual_rule = (
            f"8. visuals 最多 {visual_limit} 条，只登记画面本身承载信息的时刻：PPT、板书、"
            "代码/界面演示、图表、操作步骤；纯口播、人物特写、过渡镜头不要登记。"
            "ts 只能取「可用时间码」里的值，description 写清画面内容；没有合适画面就输出空数组。\n"
            "9. "
        )
        chinese_rule_no = 10
    else:
        visual_rule = "8. "

    system = (
        "你是长视频笔记的章节素材提取员。你的产出交给后面的成稿阶段使用，你不写文章。"
        "只输出严格 JSON，不要 Markdown 代码块，不要解释。"
    )
    user = f"""视频标题：{video_title}
章节序号：{outline.index}
章节时间区间：{format_timestamp(outline.start)} - {format_timestamp(outline.end)}（{minutes:g} 分钟）
章节专有名词提示：{"、".join(outline.terms) if outline.terms else "（无）"}
可用时间码：{timecode_text}
上一章标题（仅用于避免重复，不要输出它）：{prev_title or "（无）"}

请输出以下 JSON 结构：
{{
  "title": "本章标题：主题名词短语，8~16 字",
  "points": ["本章核心论点，一条一个完整句子"],
  "evidence": ["支撑论点的事实、例子、实验、步骤或数据"],
  "conclusion": "本章结论，一句话",
  "quotes": [{{"ts": "00:41", "text": "逐字连续的一句原话"}}],
  "open_questions": ["尚未展开或需要确认的问题"],
  "terms": [{{"term": "专有名词/术语", "meaning": "在本章中的含义"}}],
  "numbers": [{{"value": "关键数字", "context": "这个数字的口径与含义"}}]{visual_field},
  "empty": false,
  "empty_reason": ""
}}

要求：
1. {detail}{_CARD_VS_BODY_RULE}
2. 标题必须是主题名词短语（8~16 字），概括这一章在讲什么；不得照抄本章第一句，与第一句的前 6 个字不得相同，不得用疑问句原句或广告语。
3. 一章只留 1 个论点，支撑最多 3 条。同类并列项（同一流程的步骤、同一问题的检查项、并列方法）合并成 1 条「清单式支撑」，写成「引导句 + 子项列表」，子项不单独计数；不同类的内容不许塞进同一条。
4. quotes 至少 1 条：引号内必须是转写里连续说出的一句话（到句号/问号/逗号收口，不许在词中间停），不改字、不换词、不合并两句、不删中间成分、不用省略号；ts 只能取上面「可用时间码」里的值，且必须是该句所在分段的起始时间，不许估算。
5. 整章是开场寒暄、广告口播、片头片尾、纯技术故障这类无知识性内容 → `"empty": true`，在 empty_reason 用一句话写明这段是什么，不要编论点、不要写 quotes；这类章在成稿阶段降为不占编号的编者注。
6. 人名、产品名统一写法；不同含义但同名的数字必须在 numbers 的 context 里写清口径（例如「上下文窗口占用 10%」与「崩溃用户占比 10%」分两条）。
7. 只基于给定转写内容，不发明原文没有的事实；不确定的内容放进 open_questions。
{visual_rule}{_NO_TIMESTAMP_RULE}
{chinese_rule_no}. 使用中文；专有名词、技术术语、品牌与人名保留英文。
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
  "one_line_conclusion": "一句话结论：一句可被反驳的陈述",
  "highlights": ["本期看点，3~6 条，每条一个完整句子"],
  "actions": ["看完视频后可以直接执行的动作，3~8 条，每条以动词开头"]
}}

要求：
1. 一句话结论要给出明确判断，不要写“本期介绍了……”这种空话。
2. 看点覆盖全片最重要的信息，避免只复述第一章。
3. 可执行清单必须是具体动作，不要写“继续学习”这类空泛建议。
4. 结论、看点、清单之间不得互相复述：同一事实、数字、例子只出现一次，不得用已经写过的内容加长篇幅；连续 20 字与已有段落相同即视为重复。
5. {_NO_TIMESTAMP_RULE}
6. {LONG_VIDEO_SHARED_RULES}
7. 全局文案的篇幅与信息密度遵循下面的深度要求（不要输出类型骨架或章节标题）：
{depth_modifier}
8. {FORBIDDEN_STYLE_RULES}
"""
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def body_messages(
    video_title: str,
    outline: ChapterOutline,
    card: ChapterCard,
    profile: QualityProfile,
    total_duration: float = 0.0,
    note_depth: Optional[str] = None,
) -> list[dict[str, str]]:
    detail = {
        "compact": "只写本章最关键的论点与证据，次要细节不展开。",
        "standard": "覆盖本章主要论点与支撑证据，次要细节从略。",
        "rich": "保留本章全部例子、数据、反例与限定条件。",
    }.get(profile.card_detail, "覆盖本章主要论点与支撑证据，次要细节从略。")
    payload = json.dumps(card.to_dict(), ensure_ascii=False, indent=2)
    minutes = _chapter_minutes(outline)
    # 篇幅 = 档位基准区间 × 时长放大系数 × 本章时长占比；短片不放大
    budget = chapter_length_budget(
        float(outline.end) - float(outline.start), total_duration, note_depth
    )
    scale_note = ""
    if budget.scale > 1.0:
        scale_note = (
            f"（全片超过 {REFERENCE_DURATION_SECONDS // 60} 分钟基准，档位区间已按总时长放大"
            f" {budget.scale:.2f} 倍）"
        )
    system = (
        "你是长视频笔记的撰稿人。请把单章要点卡写成连贯的正文段落，"
        "只输出正文 Markdown，不要输出章节标题、不要输出代码块。"
    )
    user = f"""视频标题：{video_title}
章节序号：{outline.index}
章节标题：{outline.title}
章节时间区间：{format_timestamp(outline.start)} - {format_timestamp(outline.end)}（{minutes:g} 分钟）

章节要点卡：
{payload}

写作要求：
1. 篇幅按占比分配{scale_note}：本章时长占全片 {budget.share:.0%}，分到 {budget.low}~{budget.high} 字。素材密就写向上限，素材薄就写下限；密度不够时优先并入邻章或省略次要内容，绝不用套话、本章结论复述、已写过的例子或数字把句子拉长。
2. {detail}卡片里的其余条目是候选素材，不必全写。
3. 用连贯段落讲清论点、证据与结论，不要写成字段罗列；一章只讲 1 个论点，支撑最多 3 条，同类并列项（步骤、检查项、并列方法）写成 1 条「清单式支撑」，子项不单独计数。
4. 至少把要点卡 quotes 里的 1 条原话原样写进正文；引号内必须是完整的一句（到句读收口），不许只截半句、不许拼两句；不要自己写时间码或 `*Content-[mm:ss]*` 标记，程序会在章末回填带时间码的逐字直引。
5. 保留关键术语、数字和限定条件；不要发明要点卡之外的事实；同一人、同一产品只用一种写法，同名不同义的数字加限定语区分。
6. 禁止注水：不得用要点卡里已经写过的数字、例子或原句加长篇幅；任意两段连续 20 个字相同（引文除外）即视为重复，必须重写。
7. 不要写「本章」「如上所述」等依赖排版的指代。
8. 使用中文；专有名词保留英文。
9. {FORBIDDEN_STYLE_RULES}
"""
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]
