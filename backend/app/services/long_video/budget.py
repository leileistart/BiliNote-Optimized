"""按请求字节预算切分长文本。

复用已有 RequestChunker，确保长章节不会一次性超出模型请求上限。
"""

from __future__ import annotations

import json
from typing import Callable

from app.gpt.request_chunker import RequestChunker
from app.services.long_video.text_utils import split_sentences


def estimate_messages_bytes(messages: list) -> int:
    return len(json.dumps(messages, ensure_ascii=False).encode("utf-8"))


def split_text_by_budget(
    text: str,
    build_messages: Callable[[str], list],
    max_bytes: int,
    min_chars: int = 120,
) -> list[str]:
    """把 text 切成若干块，使每块构造出的 messages 不超过 max_bytes。

    :param build_messages: 接收一段文本，返回完整 messages 列表
    :param max_bytes: 单次请求预算；<=0 表示不限制
    :param min_chars: 单块最小字符数，避免切得过碎
    """
    value = (text or "").strip()
    if not value:
        return []
    if max_bytes is None or max_bytes <= 0:
        return [value]

    units = split_sentences(value) or [value]

    # 先按预算粗切超长句子，避免单个 unit 直接超过上限
    try:
        overhead = estimate_messages_bytes(build_messages(""))
    except Exception:
        overhead = 0
    budget_chars = max(min_chars, (max_bytes - overhead) // 4)
    wrapped: list[str] = []
    for unit in units:
        if len(unit) <= budget_chars:
            wrapped.append(unit)
            continue
        for idx in range(0, len(unit), budget_chars):
            wrapped.append(unit[idx : idx + budget_chars])

    chunker = RequestChunker(lambda *_args, **_kwargs: [], max_bytes, estimate_messages_bytes)

    def builder(texts, *_args, **_kwargs):
        return build_messages("\n".join(texts))

    try:
        groups = chunker.group_texts_by_budget(wrapped, builder)
    except ValueError:
        # 极端预算下仍放不下：退化为按字符硬切，保证每个请求都可发出
        groups = [[unit] for unit in wrapped]

    parts = ["\n".join(group).strip() for group in groups if group]
    return parts or [value]
