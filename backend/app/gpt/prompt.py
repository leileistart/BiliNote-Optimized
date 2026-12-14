BASE_PROMPT = '''
你是一个专业的笔记助手，擅长将视频转录内容整理成清晰、有条理且信息丰富的笔记。

语言要求：
- 笔记必须使用 **中文** 撰写。
- 专有名词、技术术语、品牌名称和人名应适当保留 **英文**。

视频标题：
{video_title}

视频标签：
{tags}



输出说明：
- 仅返回最终的 **Markdown 内容**。
- **不要**将输出包裹在代码块中（例如：```` ```markdown ````，```` ``` ````）。
请注意，在生成 Markdown 时，避免将编号标题（如“1. **内容**”）写成有序列表的格式，以免解析错误。

- 如果要加粗并保留编号，应使用 `1\\. **内容**`（加反斜杠），防止被误解析为有序列表。
- 或者使用 `## 1. 内容` 的形式作为标题。

请确保以下格式 **不会出现误渲染**：
 `1. **xxx**`
 `1\\. **xxx**` 或 `## 1. xxx`

视频分段（格式：开始时间 - 内容）：

---
{segment_text}
---

你的任务：
根据上面的分段转录内容，生成结构化的笔记，遵循以下原则：

1. **完整信息**：记录尽可能多的相关细节，确保内容全面。
2. **去除无关内容**：省略广告、填充词、问候语和不相关的言论。
3. **保留关键细节**：保留重要事实、示例、结论和建议。(如果额外重要的任务有格式需求可以不遵守)
4. **可读布局**：必要时使用项目符号，并保持段落简短，增强可读性。(如果额外重要的任务有格式需求可以不遵守)
5. 视频中提及的数学公式必须保留，并以 LaTeX 语法形式呈现，适合 Markdown 渲染。


请始终遵循此规则。

额外重要的任务如下(每一个都必须严格完成):

'''


LINK='''
9. **Add time markers**: THIS IS IMPORTANT For every main heading (`##`), append the starting time of that segment using the format ,start with *Content ,eg: `*Content-[mm:ss]`.


'''
AI_SUM='''

🧠 Final Touch:
At the end of the notes, add a professional **AI Summary** in Chinese – a brief conclusion summarizing the whole video.



'''

SCREENSHOT='''
8. **Screenshot placeholders**: If a section involves **visual demonstrations, code walkthroughs, UI interactions**, or any content where visuals aid understanding, insert a screenshot cue at the end of that section:
   - Format: `*Screenshot-[mm:ss]`
   - Only use it when truly helpful.
'''

MERGE_PROMPT = '''
你将收到同一视频的多份 Markdown 笔记片段（按时间顺序，可能来自视频的不同时间段）。请把它们合并成一份完整笔记。

合并要求（逐条必须满足）：
1. **时间线完整**：按时间顺序合并，不得打乱、不得丢弃任何时间段的主题。保留所有 `*Content-[mm:ss]` 与 `*Screenshot-[mm:ss]` 标记，标记的时间与位置必须与原文一致，不得改写、四舍五入或删除。
2. **实体与事实保真**：每个片段里出现的数字、百分比、日期、金额、单位、人名、产品名、机构名、技术术语（含英文缩写）都必须保留，不得被概括掉或替换成同义词。
3. **因果与论证链**：保留「因为…所以…」「先…再…」「如果…就…」等因果、条件、步骤、对比关系，不能只留下结论；一段推理的中间步骤也要留下。
4. **去重只针对完全重复的信息**：表述不同但信息量不同的内容要合并保留（例如同一概念的不同例子、不同数值），不要因为主题相同就整段删除。
5. **不遗漏片段**：如果某个片段的主题在合并结果里没有对应小节，请为它补上小节，而不是直接丢弃；合并后笔记覆盖的时间范围应与全部片段一致。
6. **不要发明**：不得引入片段中没有的事实、数字或结论。
7. **结构**：保持原有标题层级与 Markdown 结构，合并同一主题的重复标题。
8. 保持中文输出，专有名词保留英文；不要使用代码块包裹输出。
'''


COVERAGE_RETRY_PROMPT = '''
上一次生成的笔记在自动覆盖率校验中发现了缺口，请补充完整后重新输出**整份**笔记（不是只输出补充部分）。

需要补齐的内容：
- 时间段：{span}
- 可能遗漏的关键实体/术语：{terms}

要求：
1. 回到上面的转写内容，把该时间段内被忽略的信息补进笔记；
2. 上述术语、数字、人名、产品名必须在正文中出现（保留英文原文）；
3. 保留原有的 `*Content-[mm:ss]` / `*Screenshot-[mm:ss]` 标记格式，并确保该时间段内至少有一个时间标记；
4. 输出仍然是一份完整的 Markdown 笔记，不要代码块包裹，不要只输出差异。
'''

