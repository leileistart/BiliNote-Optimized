import re


def prepend_source_link(markdown: str | None, source_url: str) -> str | None:
    """
    在笔记开头添加来源链接；若首个非空行已包含来源链接，则更新该行并避免重复。
    """
    if markdown is None:
        return None

    source = (source_url or "").strip()
    if not source:
        return markdown

    header = f"> 来源链接：{source}"
    lines = markdown.splitlines()
    first_non_empty_idx = None
    for idx, line in enumerate(lines):
        if line.strip():
            first_non_empty_idx = idx
            break

    if first_non_empty_idx is not None:
        first_line = lines[first_non_empty_idx].strip()
        if first_line.startswith("> 来源链接：") or first_line.startswith("来源链接："):
            lines[first_non_empty_idx] = header
            return "\n".join(lines)

    if markdown.strip():
        return f"{header}\n\n{markdown}"
    return header


def replace_content_markers(markdown: str, video_id: str, platform: str = 'bilibili') -> str:
    """
    替换 *Content-04:16*、Content-04:16 或 Content-[04:16] 为超链接，跳转到对应平台视频的时间位置

    小红书 / 小宇宙没有稳定的「带 t= 参数」时间跳转（链接形态会变、播客页不认），
    因此这两个平台只输出纯文本 `[mm:ss]`，不生成伪时间链接。
    """
    # 匹配三种形式：*Content-04:16*、Content-04:16、Content-[04:16]，连同前后星号一起吃掉；
    # 超过一小时的视频使用 h:mm:ss，避免只截取后两段。
    pattern = (
        r"(?:\*?)Content-(?:\[(\d{1,3}):(\d{2})(?::(\d{2}))?\]"
        r"|(\d{1,3}):(\d{2})(?::(\d{2}))?)(?:\*?)"
    )

    safe_video_id = video_id

    def replacer(match):
        first, second, third = match.group(1, 2, 3)
        if first is None:
            first, second, third = match.group(4, 5, 6)
        first, second = int(first), int(second)
        if third is None:
            hours = 0
            minutes, seconds = first, second
            label = f"{minutes:02d}:{seconds:02d}"
        else:
            hours = first
            minutes, seconds = second, int(third)
            label = f"{hours}:{minutes:02d}:{seconds:02d}"
        total_seconds = hours * 3600 + minutes * 60 + seconds

        if platform == 'bilibili':
            video_id = video_id.replace("_p", "?p=")
            url = f"https://www.bilibili.com/video/{video_id}&t={total_seconds}"
            parsed_video_id = safe_video_id.replace("_p", "?p=")
            url = f"https://www.bilibili.com/video/{parsed_video_id}&t={total_seconds}"
        elif platform == 'youtube':
            url = f"https://www.youtube.com/watch?v={video_id}&t={total_seconds}s"
            url = f"https://www.youtube.com/watch?v={safe_video_id}&t={total_seconds}s"
        elif platform == 'douyin':
            url = f"https://www.douyin.com/video/{video_id}"
            url = f"https://www.douyin.com/video/{safe_video_id}"
            return f"[原片 @ {label}]({url})"
        elif platform in ('xiaohongshu', 'xiaoyuzhou'):
            # 纯文本时间戳：保留可读性，但不生成会 404 的伪跳转链接
            return f"[{label}]"
        else:
            return f"({label})"

        return f"[原片 @ {label}]({url})"

    return re.sub(pattern, replacer, markdown)

