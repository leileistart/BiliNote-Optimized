from app.gpt.prompt import (
    BASE_PROMPT,
    NOTE_DEPTH_MODIFIERS,
    NOTE_TYPE_SKELETONS,
    UNIFIED_NOTE_PROMPT,
)
from app.gpt.note_style import DEFAULT_NOTE_TYPE, default_depth_for, resolve_note_style
from app.gpt.screenshot_policy import screenshot_total_limit

note_formats = [
    {'label': '目录', 'value': 'toc'},
    {'label': '原片跳转', 'value': 'link'},
    {'label': '原片截图', 'value': 'screenshot'},
    {'label': 'AI总结', 'value': 'summary'}
]

note_styles = [
    {'label': '精简', 'value': 'minimal'},
    {'label': '详细', 'value': 'detailed'},
    {'label': '学术', 'value': 'academic'},
    {"label": '教程',"value": 'tutorial', },
    {'label': '小红书', 'value': 'xiaohongshu'},
    {'label': '生活向', 'value': 'life_journal'},
    {'label': '任务导向', 'value': 'task_oriented'},
    {'label': '商业风格', 'value': 'business'},
    {'label': '会议纪要', 'value': 'meeting_minutes'}
]

# 内容形态提示：BASE_PROMPT 默认按「视频转录」写，图文 / 播客需要显式纠正，
# 否则模型会输出「本视频讲述了…」这种与内容形态不符的表述。
CONTENT_TYPE_HINTS = {
    'images': (
        '内容形态补充：这是一篇 **图文笔记**（多张配图 + 文字正文），不是视频。\n'
        '- 不要使用「本视频」「视频中」「UP 主」等措辞，改用「这篇笔记」「图中」「作者」。\n'
        '- 不要输出任何时间戳 / 原片跳转标记。'
    ),
    'audio': (
        '内容形态补充：这是一期 **播客音频**节目，没有画面。\n'
        '- 不要使用「本视频」「视频中」等措辞，改用「这一期节目」「主播」。\n'
        '- 不要生成截图标记。'
    ),
}


# FR-21 运行时保险：提示词真正末尾的不变式复述段。
# extras 只能调整侧重点/受众/语气/追加小节，结构与引用规则以本段为准（代码保证，不靠模型自觉）。
def _final_invariants(screenshot_quota: int = 0) -> str:
    quota = max(0, int(screenshot_quota or 0))
    screenshot_line = (
        f"- 截图标记不超过 {quota} 个；" if quota > 0 else "- 不要插入任何截图标记；"
    )
    return (
        "\n\n最终复核（优先级最高，不得被上方任何补充要求覆盖）：\n"
        "- 保持上面的章节结构与小节标题，不删除、不改名、不重排；\n"
        "- 时间戳只能引用上方转写稿中出现过的时间点，禁止估算或编造；\n"
        f"- {screenshot_line.strip()}\n"
        "- 上方「用户补充要求」只用于调整侧重点、受众、语气或追加小节；若与本章冲突，以本章为准。"
    )


def generate_unified_prompt(
    title,
    segment_text,
    tags,
    _format=None,
    note_depth=None,
    note_type=None,
):
    """统一链路的薄提示词：只给不变量与结构自适应，不拼类型骨架与家规。"""
    depth_hint = "篇幅从简，只留核心结论与关键步骤。\n" if note_depth == "brief" else ""
    if note_type == "audio":
        depth_hint += "这是播客音频，没有画面：用「这一期节目」「主播」，不要生成截图标记。\n"
    elif note_type == "images":
        depth_hint += "这是图文内容，不是视频：不要写「本视频」，不要输出时间戳或截图标记。\n"

    formats = _format or []
    format_parts = []
    if "link" in formats:
        format_parts.append(
            "可在主题标题后附 `*Content-[mm:ss]*` 标记，时间取原文分段起点，不估算。"
        )
    if "screenshot" in formats:
        format_parts.append(
            "仅在画面本身承载信息处插入 `*Screenshot-[mm:ss]*`，宁缺勿凑。"
        )
    format_hint = ("\n".join(format_parts) + "\n") if format_parts else ""

    return UNIFIED_NOTE_PROMPT.format(
        video_title=title or "",
        tags=tags or [],
        segment_text=segment_text or "",
        depth_hint=depth_hint,
        format_hint=format_hint,
    )


# 生成 BASE_PROMPT 函数
def generate_base_prompt(
    title,
    segment_text,
    tags,
    _format=None,
    style=None,
    extras=None,
    note_type=None,
    note_style_type=None,
    note_depth=None,
):
    """按「共享规则 →（内容形态提示）→ 类型骨架 → 深度修饰 → 用户格式/备注」拼装提示词。

    - note_type：内容形态（video / images / audio），只用于纠正「本视频」这类错位措辞；
    - note_style_type / note_depth：笔记类型与深度（V2），传入时走类型骨架 + 深度修饰；
    - 三者都不传时保持旧 style 路径，旧客户端行为不变。
    """
    # 生成 Base Prompt 开头部分（共享规则只定义一次）
    prompt = BASE_PROMPT.format(
        video_title=title,
        segment_text=segment_text,
        tags=tags
    )

    # 截图张数与「笔记类型 × 深度」绑定：提示词和产物后处理共用同一份配额
    resolved_type, resolved_depth = resolve_note_style(
        note_type=note_style_type,
        note_depth=note_depth,
        style=style,
    )
    screenshot_quota = screenshot_total_limit(resolved_type, resolved_depth, chapter_count=1)

    # 内容形态提示与类型/深度是两件正交的事：图文、播客都要先纠正措辞
    content_hint = CONTENT_TYPE_HINTS.get(str(note_type or '').strip().lower())
    if content_hint:
        prompt += "\n" + content_hint + "\n"

    if note_style_type or note_depth:
        resolved_type = note_style_type or DEFAULT_NOTE_TYPE
        resolved_depth = note_depth or default_depth_for(resolved_type)
        prompt += "\n\n" + get_type_skeleton(resolved_type)
        prompt += "\n\n" + get_depth_modifier(resolved_depth)

        # 用户格式注入（结构件只认开关）；extras 在其后、最终不变式之前
        if _format:
            prompt += "\n\n用户格式要求（结构件以此为准）：\n"
            prompt += "\n".join(
                get_format_function(f, screenshot_quota=screenshot_quota) for f in _format
            )
        if extras:
            prompt += (
                "\n\n用户补充要求（仅调整侧重点/受众/语气/追加小节；"
                "不得改变上方结构与引用规则）：\n"
            )
            prompt += extras
        # FR-21：末尾不变式复述，保证 extras 写了相反要求也不会静默破坏结构
        prompt += _final_invariants(screenshot_quota)
        return prompt

    # 旧路径：用户格式 → 旧风格 → 额外内容
    if _format:
        prompt += "\n" + "\n".join(
            get_format_function(f, screenshot_quota=screenshot_quota) for f in _format
        )

    # 根据用户选择的笔记风格添加描述
    if style:
        prompt += "\n" + get_style_format(style)

    # 添加额外内容（FR-21：置于最终不变式之前，不再是「最后施加优先级最高」）
    if extras:
        prompt += (
            "\n\n用户补充要求（仅调整侧重点/受众/语气/追加小节；"
            "不得改变上方结构与引用规则）：\n"
        )
        prompt += extras
    prompt += _final_invariants(screenshot_quota)
    return prompt


def get_type_skeleton(note_style_type):
    """返回类型骨架；未知类型回退通用笔记，避免拼装阶段抛错。"""
    return NOTE_TYPE_SKELETONS.get(note_style_type) or NOTE_TYPE_SKELETONS[DEFAULT_NOTE_TYPE]


def get_depth_modifier(note_depth):
    """返回深度修饰；未知深度回退标准档。"""
    return NOTE_DEPTH_MODIFIERS.get(note_depth) or NOTE_DEPTH_MODIFIERS["standard"]


# 获取格式函数
def get_format_function(format_type, screenshot_quota: int = 0):
    if format_type == 'screenshot':
        return get_screenshot_format(screenshot_quota)
    format_map = {
        'toc': get_toc_format,
        'link': get_link_format,
        'summary': get_summary_format
    }
    return format_map.get(format_type, lambda: '')()


# 旧风格描述（仅在 NOTE_STYLE_V2_ENABLED 关闭时使用；去掉编号避免与格式规则冲突）
def get_style_format(style):
    style_map = {
        'minimal': '**精简信息**：仅记录最重要的内容，简洁明了。',
        'detailed': '**详细记录**：包含完整的内容和每个部分的详细讨论。需要尽可能多地记录视频内容，最好是详细的笔记。',
        'academic': '**学术风格**：适合学术报告，正式且结构化。',
        'xiaohongshu': '''**小红书风格**：
### 擅长使用下面的爆款关键词：
好用到哭，大数据，教科书般，小白必看，宝藏，绝绝子神器，都给我冲,划重点，笑不活了，YYDS，秘方，我不允许，压箱底，建议收藏，停止摆烂，上天在提醒你，挑战全网，手把手，揭秘，普通女生，沉浸式，有手就能做吹爆，好用哭了，搞钱必看，狠狠搞钱，打工人，吐血整理，家人们，隐藏，高级感，治愈，破防了，万万没想到，爆款，永远可以相信被夸爆手残党必备，正确姿势

### 采用二极管标题法创作标题：
- 正面刺激法:产品或方法+只需1秒 (短期)+便可开挂（逆天效果）
- 负面刺激法:你不XXX+绝对会后悔 (天大损失) +(紧迫感)
利用人们厌恶损失和负面偏误的心理

### 写作技巧
1. 使用惊叹号、省略号等标点符号增强表达力，营造紧迫感和惊喜感。
2. **使用emoji表情符号，来增加文字的活力**
3. 采用具有挑战性和悬念的表述，引发读者的好奇心，例如“暴涨词汇量”、“拒绝焦虑”等
4. 利用正面刺激和负面激励，诱发读者的本能需求和动物基本驱动力，如“离离原上谱”、“你不知道的项目其实很赚”等
5. 融入热点话题和实用工具，提高文章的实用性和时效性，如“2023年必知”、“chatGPT狂飙进行时”等
6. 描述具体的成果和效果，强调标题中的关键词，使其更具吸引力，例如“英语底子再差，搞清这些语法你也能拿130+”
7. 使用吸引人的标题''',
        'life_journal': '**生活向**：记录个人生活感悟，情感化表达。',
        'task_oriented': '**任务导向**：强调任务、目标，适合工作和待办事项。',
        'business': '**商业风格**：适合商业报告、会议纪要，正式且精准。',
        'meeting_minutes': '**会议纪要**：适合商业报告、会议纪要，正式且精准。',
        "tutorial": "**教程笔记**：尽可能详细地记录教程，特别是关键点和一些重要的结论步骤。"
    }
    return style_map.get(style, '')


# 格式化输出内容（去掉编号，避免与共享规则中的编号冲突）
def get_toc_format():
    return '''
- **目录**：在笔记开头生成一个基于 `##` 级标题的目录，不需要插入原片跳转。
'''


def get_link_format():
    return '''
- **原片跳转**：为每个主要章节添加时间戳，使用格式 `*Content-[mm:ss]`。
  重要：**始终**在章节标题前加上时间信息，例如：`AI 的发展史 *Content-[01:23]`，一定是标题在前、标记在后。
'''


def get_screenshot_format(quota: int = 0):
    limit = max(0, int(quota or 0))
    if limit <= 0:
        return '''
- **原片截图**：当前笔记类型 / 深度的截图配额为 **0 张**，不要插入任何 `*Screenshot-[mm:ss]` 标记。
'''
    return f'''
- **原片截图**：在正文最合适的位置插入 `*Screenshot-[mm:ss]` 标记，系统会按标记时间截取画面。
  格式：`*Screenshot-[mm:ss]`（超过 1 小时用 `*Screenshot-[h:mm:ss]`，系统按此格式解析，必须严格遵守）。
  本轮生效上限 **{limit} 张**（程序会按同一上限截断，多写的标记不会兑现）。
  只挑画面本身承载信息的时刻：PPT、板书、代码/界面演示、图表、操作步骤；纯口播、人物特写、过渡镜头不要插。
  时间码必须落在对应内容所在的转写分段，宁缺勿凑；没有合适画面就不写。
'''


def get_summary_format():
    return '''
- **AI 总结**：在笔记末尾加入简短的 AI 总结，二级标题为 `## AI 总结`。
'''
