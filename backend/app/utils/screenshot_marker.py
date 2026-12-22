import re
from typing import List, Tuple


def extract_screenshot_timestamps(markdown: str) -> List[Tuple[str, int]]:
    """提取截图标记：支持 mm:ss 与 h:mm:ss，返回 (原始标记, 秒数)。"""
    pattern = (
        r"(\*?Screenshot-(?:\[((?:\d{1,2}:)?\d{2}:\d{2})\]"
        r"|((?:\d{1,2}:)?\d{2}:\d{2})))"
    )
    results: List[Tuple[str, int]] = []
    for match in re.finditer(pattern, markdown):
        stamp = match.group(2) or match.group(3)
        parts = [int(item) for item in stamp.split(":")]
        if len(parts) == 2:
            total_seconds = parts[0] * 60 + parts[1]
        else:
            total_seconds = parts[0] * 3600 + parts[1] * 60 + parts[2]
        results.append((match.group(1), total_seconds))
    return results
