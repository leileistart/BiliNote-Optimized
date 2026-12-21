# 视频 / 播客转写 → 高质量笔记：开源方案调研与试验设计

> 调研时间：2026-12-21 ｜ 范围：只做调研与方案，不改产品代码
> star 数为当日通过 [shields.io](https://shields.io) 读取的 GitHub 数值（四舍五入到 k），许可证以仓库 README / LICENSE badge 为准。

## 0. 结论速览

1. **没有可以直接接入、许可证干净、又覆盖 B 站 + 长视频 + 中文的「转写 → 笔记」服务**。最接近的两个：BibiGPT 托管 MCP（要账号、要付费、数据出境）和 BiliSum（MIT，但接入等于再引一套完整 pipeline）。提示词层还是得自研。
2. **「固定骨架 vs 自由组织」不是二选一**。现有证据显示：骨架提升覆盖度、格式稳定性和可解析性，但会拉低连贯性与沉浸感，并且在内容本身有强依赖时反而更差（Skeleton-of-Thought 实测：diversity / relevance 上升，coherence / immersion 下降；写作类问题表现最差）。最优解是 **「最小结构契约 + 内容自由 + 禁止填空 + 分块只出素材、合并再成稿」**。
3. 我们当前真正的结构性问题可能不在"骨架太死"，而在**分块阶段每块都生成了一篇"完整笔记"**：每块都带导语/总结/结尾，合并时只能靠 LLM 去重，天然产生重复段落和结构漂移。audio-tldr（分节只出素材）和 ytkn（分块只出 chunk takeaways）恰好是相反做法；BiliSum 虽然也逐块出结构化摘要，但它在合并后有代码兜底，避免整篇重写失控。
4. 最值得试的三件事（按性价比排序）：**B 臂「提示词减负」→ 分块素材化 + 合并兜底 → 两遍生成（提纲→成稿）**。前两件都是小改动，第三件会翻倍延迟，建议 A/B 通过后再上。
5. 候选清单（详见第 2 节）：

| 项目 | 一句话价值 | 规模 / 许可 |
|---|---|---|
| [lycohana/BiliSum](https://github.com/lycohana/BiliSum) | 与 BiliNote 同赛道，唯一把「分块摘要 + LLM 合并 + 代码兜底」写完整的项目 | ~736★ / MIT |
| [danielmiessler/fabric](https://github.com/danielmiessler/fabric) | 把提示词拆成可复用 pattern，youtube_summary / extract_wisdom 是"目标+步骤+输出约束"的范本 | ~45k★ / MIT |
| [aawhb/ytkn](https://github.com/aawhb/ytkn) | 面向 Obsidian 的视频笔记插件，模板家族 + 可选章节 + 硬性反编造规则做得最细 | ~11★ / GPL-3.0 |
| [AugustusW/audio-tldr-skill](https://github.com/AugustusW/audio-tldr-skill) | Claude Skill：分节素材 → 合并成稿，纠错提示词带精确 span 与 JSON 输出 | ~47★ / MIT |
| [wendy7756/AI-Video-Transcriber](https://github.com/wendy7756/AI-Video-Transcriber) | 字幕优先 + 转写清洗 + "行政摘要"硬约束提示词 | ~3.5k★ / Apache-2.0 |
| [JimmyLv/BibiGPT-v1](https://github.com/JimmyLv/BibiGPT-v1) | B 站视频总结的祖师爷，极简提示词的对照组样本 | ~6.3k★ / GPL-3.0 |
| [LangChain summarization tutorial](https://python.langchain.com/docs/tutorials/summarization/) | stuff / map-reduce 的标准写法与取舍 | 父仓 ~151k★ / MIT |
| [salesforce/booksum](https://github.com/salesforce/booksum) | 长文分层（段/章/书）摘要基准，说明"章节级对齐"为什么必要 | ~200★ / BSD-3-Clause |

## 1. 我们现在的做法（代码事实）

任务背景里说的「7 种类型 × 3 档深度固定骨架（导语 / 30 秒看懂 / 逻辑轴 / 章节详解 / 术语与数字 / 行动 / 存疑）」，在本仓库快照里没有对应实现——全仓搜不到这些字面量。快照里的提示词仍是旧版结构：

- 单一基础提示词 + 风格追加：[prompt.py](../backend/app/gpt/prompt.py#L1-L48) 的 `BASE_PROMPT`，风格由 [prompt_builder.py](../backend/app/gpt/prompt_builder.py#L24-L43) 里的 `style_map` 拼接（精简/详细/学术/小红书/…）。
- 长文本处理：按**字节预算**切段（不是按语义/章节），见 [request_chunker.py](../backend/app/gpt/request_chunker.py#L64)；每个分块都用同一份 `BASE_PROMPT` + 同一风格再生成一遍完整笔记，见 [universal_gpt.py](../backend/app/gpt/universal_gpt.py#L331-L411)。
- 合并：把所有分块产出原样拼给模型，指令只有"合并与去重、保持原结构、保留时间戳标记"，见 [prompt.py](../backend/app/gpt/prompt.py#L71-L78) 的 `MERGE_PROMPT` 与 [universal_gpt.py](../backend/app/gpt/universal_gpt.py#L94-L100)。

这套流程有三个可预期的病灶：

1. **重复与漂移**：N 个分块 = N 份"导语 + 总结 + 行动项"，合并时让模型删重复，等于让 LLM 做结构化 diff，失败就会残留重复章节或把不同章节的观点糅在一起。
2. **信息在分块处丢失**：字节切分可能把一句话、一个论点切两半，两个分块各写一半，合并阶段没有原文可回查。
3. **提示词与内容互相打架**：当视频内容不适合骨架（例如一段密集访谈、一段代码走读），模型只能拿空话填格子——这正是"差强人意"的典型观感。

> 如果线上的 7×3 骨架确实存在于外发版/配置层，上面第 1、3 条同样成立，而且第 3 条会更严重（格子越多，填空压力越大）。

## 2. 候选清单

### 2.1 视频 / 播客转写变笔记

#### ① lycohana/BiliSum — 最值得逐行读的同赛道项目

- **地址 / 规模**：https://github.com/lycohana/BiliSum ｜ ~736★ ｜ MIT
- **核心做法**
  - 输出是 **JSON 数据契约**而不是 Markdown 骨架：顶层只有 `title / overview / bulletPoints / chapters / chapterGroups` 五个字段（[prompt_library.py](https://github.com/lycohana/BiliSum/blob/main/packages/infra/src/video_sum_infra/prompt_library.py)）。
  - 11 个内容预设（通用、技术教程、学术讲座、会议记录、新闻、纪录片访谈、产品评测、读书笔记、娱乐、外语学习、课程学习），每个预设只给两段**目标（goal）+ 写作重点（focus）**，不给逐节小标题。
  - 系统提示词极短且只有三条：严谨克制、忠实原文不得编造、只输出 JSON。
  - 长文：按 2200 字目标切块、2 段重叠、并发 2、失败重试（[configuration.md](https://github.com/lycohana/BiliSum/blob/main/docs/configuration.md)）；合并时**先让 LLM 合并，再用代码兜底**——`_merge_structured_summary` 校验章节数量与覆盖，不足就回填分块结果（[real.py](https://github.com/lycohana/BiliSum/blob/main/packages/core/src/video_sum_core/pipeline/real.py)）。
- **能直接借**：合并阶段的"代码兜底"思路；goal + focus 的双段式预设（比逐节骨架更抗填空）；JSON 字段作为前后端契约。
- **不能借**：它是桌面应用 + 独立 ASR 栈，整体接入等于并行维护第二套 pipeline；预设偏"摘要卡片"，不是长文笔记。

#### ② danielmiessler/fabric — 提示词工程的"零件库"

- **地址 / 规模**：https://github.com/danielmiessler/fabric ｜ ~45k★ ｜ MIT
- **核心做法**
  - 每个 pattern 是一个 `system.md`，结构固定为 IDENTITY / PURPOSE → STEPS → OUTPUT INSTRUCTIONS，几乎全部走 system 角色（作者自述"一年多实践里 system 效果更好"）。
  - `youtube_summary`：先"通读全文 → 找主题 → 记关键时刻 → 容忍转写错误 → 找自然分段 → 提时间戳"，再要求"用反映视频组织的标题分层 + 每节前加 `[HH:MM:SS]`"——**结构由内容决定，提示词只规定"要有层级和时间戳"**。
  - `extract_wisdom`：用**数量区间**制造密度压力（20–50 条 ideas、10–20 条 insights、15–30 条 quotes…），这是"用约束换信息量"的经典写法。
- **能直接借**：STEPS 之前先"take a step back / 逐步思考"的引导；数量区间约束；时间戳格式约定；pattern 化的提示词组织方式（我们完全可以把"章节详解""术语表"拆成独立 pattern）。
- **不能借**：pattern 面向通用文本，没有长视频分块与合并策略；也没有中文笔记的产品化形态。

#### ③ aawhb/ytkn (YT Knowledge Notes) — Obsidian 场景最完整

- **地址 / 规模**：https://github.com/aawhb/ytkn ｜ ~11★ ｜ GPL-3.0
- **核心做法**
  - 共享硬规则（`SHARED_BASE_INSTRUCTIONS`）：只用转写里明确支持的信息、不确定就省略、不许编造工具/指标/阈值、只改明显转写错误、不输出 H1、不加 Source/Transcript 段、**空章节直接省略、禁止写 "n/a" 这类填充**。
  - 6 个模板家族：general / study / implementation / deep-dive / full-extract / research；每个模板的章节都标 `required: false`，并附"什么时候该省略"。
  - 读者水平（intro / intermediate / advanced）作为独立控制项，只改解释深度，不改结构。
  - 长转写：分块阶段要求输出 `## Chunk Takeaways / ## Important Details / ## Open Questions`，并明确"**不要写最终笔记**"；合成阶段只喂分块摘要，且要求"最终答案里不要提 chunk"（[promptService.ts](https://github.com/aawhb/ytkn/blob/main/src/ai/promptService.ts)）。
- **能直接借**：硬规则清单（几乎可以照抄语义）；"可选章节 + 空则省略"；分块只出素材、合成再成稿的两段式；Obsidian callout / `[[双链]]` 等导出细节。
- **不能借**：GPL-3.0，**代码和提示词文本都不建议整段搬进 MIT 项目**；只支持 YouTube 字幕，没有 B 站和 ASR 兜底；star 很少，工程稳定性未经大规模验证。

#### ④ AugustusW/audio-tldr-skill — Claude Skill 里最干净的"两阶段"实现

- **地址 / 规模**：https://github.com/AugustusW/audio-tldr-skill ｜ ~47★ ｜ MIT
- **核心做法**
  - 阶段 1 本地转写并落盘缓存（同源重复请求直接复用），阶段 2 才做摘要——**转写与总结解耦**，正好对应我们 `transcript.json` 缓存。
  - 长稿按节处理，节提示词明确写"**后面还有一步会把各节笔记合并成最终稿，所以不要写引言和结论**"，并要求"每个专名、数字、日期、产品都必须出现""时间戳只能照抄，不许编"。
  - 纠错提示词（`correct.md`）是少见的工程化写法：只允许"同音/近音"替换，禁止改写、禁止去口水词、禁止补词；输出 JSON 数组，带 `before/after` 4–8 字上下文和 `scope: once|all`，保证可以安全地做字符串替换。
  - 模板 `key-summary.md` 里"时间轴"是**条件章节**：时长 > 20 分钟且存在明显话题切换才写，否则省略；估算的时间必须带 `~` 标记为猜测。
- **能直接借**：分节提示词那段"不要写引言结论"（直接治我们的合并重复）；纠错 JSON 协议；条件章节；`~` 标记估算时间戳的诚实做法。
- **不能借**：面向单机 CLI，不是服务端；没有 B 站下载链路。

#### ⑤ wendy7756/AI-Video-Transcriber — 转写清洗 + 摘要约束的工程样本

- **地址 / 规模**：https://github.com/wendy7756/AI-Video-Transcriber ｜ ~3.5k★ ｜ Apache-2.0
- **核心做法**
  - 字幕优先：有官方字幕就直接取，没有才 Whisper，省掉下载和识别。
  - 转写清洗是独立 stage：修错别字、补断句、按语义重排段落，长文本分块处理并做重叠拼接（[summarizer.py](https://github.com/wendy7756/AI-Video-Transcriber/blob/main/backend/summarizer.py)）。
  - 摘要提示词只给硬约束：180–450 词、只要主论点 + 3–7 条要点 + 关键数字、**不许复述原文、不许"以下是……"开场、不许客套结尾、不要装饰性小标题**。
- **能直接借**：清洗 stage 与摘要 stage 分离；"不要装饰性小标题 / 不要开场白 / 不要客套结尾"这三条反废话约束；执行摘要的长度区间。
- **不能借**：产物是"摘要"而不是"可复习的笔记"，章节、术语、时间戳都不是重点；Apache-2.0 商用需保留声明。

#### ⑥ JimmyLv/BibiGPT-v1 — 极简提示词的对照组

- **地址 / 规模**：https://github.com/JimmyLv/BibiGPT-v1 ｜ ~6.3k★ ｜ GPL-3.0
- **核心做法**
  - 系统提示词就一段话："扮演教育内容创作者，用中文总结字幕精华，修正错别字，无序列表，不超过 N 条，不重复，简洁完整"。带时间戳版本只多要求"每句前加开始时间"。
  - 用户提示词给一个模板：`## Summary` + `## Highlights` + 要点列表，可配 emoji、层级、详细度（[prompt.ts](https://github.com/JimmyLv/BibiGPT-v1/blob/main/lib/openai/prompt.ts)）。
- **能直接借**：作为 A/B 的"最小提示词"基线非常合适——它证明"少约束"能把内容交给模型组织，但也暴露了问题：条目数固定、没有章节概念、长视频只能截断（`limitTranscriptByteLength`）。
- **不能借**：GPL-3.0；v1 已停止维护，正式能力在托管产品里；对长视频基本没有方案。

### 2.2 长文 map-reduce 与合并防丢

#### ⑦ LangChain summarization（stuff / map-reduce / refine）

- **地址 / 规模**：https://python.langchain.com/docs/tutorials/summarization/ ｜ 父仓 ~151k★ ｜ MIT
- **核心做法**：stuff（全部塞进一次调用）、map-reduce（分批摘要，再摘要这些摘要）、refine（逐段滚动迭代）。文档明确把 map-reduce 定位为"文档集合大时用"，代价是**摘要的摘要会丢细节**；refine 保真更好但串行、慢。
- **能直接借**：把"分块粒度"和"合并策略"当成两个独立可调参数；refine 适合做"合并阶段只允许增补、不允许重写"的变体。
- **不能借**：只是通用抽象，不含视频时间轴、截图标记、中文笔记排版。

#### ⑧ salesforce/booksum + BookSum 论文

- **地址 / 规模**：https://github.com/salesforce/booksum ｜ ~200★ ｜ BSD-3-Clause；论文 https://arxiv.org/abs/2105.08209
- **核心做法**：提供段级 / 章级 / 书级三层人工摘要，用来暴露"长程因果与时序依赖"这个难点；论文的核心观察是——短文本摘要那套（新闻式、导语偏置）在长文上不成立，必须有层级。
- **能直接借**：评测思路——**用"章级摘要"当金标准来测合并阶段是否丢章**；以及"不要指望一次调用覆盖全书"的产品假设。
- **不能借**：文学叙事数据，与教程/播客分布不同；不能当训练数据直接用于我们的场景。

### 2.3 转写稿清洗（去口水词 / 断句 / 说话人分离）

这一类没有"高星单一项目"，成熟做法是**分层处理**，而不是丢给 LLM 重写：

| 层 | 现成方案 | 做法 | 是否建议用 |
|---|---|---|---|
| 词级对齐 / 说话人分离 | [WhisperX](https://github.com/m-bain/whisperX)（~27k★, BSD-2-Clause） | 词级时间戳 + 强制对齐 + pyannote 说话人分离；输出带 `[SPEAKER_00]` 的段落 | 采访/播客类值得上；纯讲解视频收益有限，且增加依赖 |
| 同音错字纠错 | [audio-tldr `correct.md`](https://github.com/AugustusW/audio-tldr-skill/blob/main/skills/audio-tldr/prompts/correct.md)（MIT） | 只允许同音/近音替换，禁止改写/去口语/补词，输出带 `before/after` 定位的 JSON | **推荐**：B 站 ASR 的专名错误主要靠这个 |
| 断句 / 分段 | [AI-Video-Transcriber `summarizer.py`](https://github.com/wendy7756/AI-Video-Transcriber/blob/main/backend/summarizer.py)（Apache-2.0） | 分块做"修错别字 + 补断句 + 按语义重排段落"，带重叠拼接 | 可借鉴，但要控制块大小，否则同样是"改写" |
| 去口水词 | 无成熟开源专用方案 | 我们核对到的提示词里都没有显式"删除口水词"步骤：fabric / ytkn 只说"区分正文与赞助/填充内容"，AI-Video-Transcriber 明确写"不要添加或删除实际内容" | **不建议用 LLM 删除**：丢的是可溯源的原始表述，且容易连带删掉语气里的限定条件 |

结论：清洗要做，但目标是**"可检索、可核对"**而不是"读起来像文章"。口水词交给模型在成稿时忽略即可，不要在转写层删掉。

## 3. 横向对比：提示词策略矩阵

| 项目 | 结构强度 | 结构来源 | 防编造手段 | 长文策略 | 反废话手段 |
|---|---|---|---|---|---|
| BiliNote（现状） | 高（7 类型×3 深度骨架） | 预先定义的小节 | 仅"保留关键细节" | 字节切块，每块出完整笔记，LLM 合并 | 弱（靠"省略无关内容"） |
| BiliSum | 中（JSON 五字段） | 数据契约 + goal/focus | 系统提示词三条 + "不要编造/不要补外部背景" | 2200 字切块 + 重叠 + LLM 合并 + 代码兜底 | 中（"避免模板化空话"） |
| fabric | 低-中（步骤 + 输出格式） | 内容决定层级，提示词只定格式 | "容忍转写错误但据上下文推断" | 无（单次） | 中（数量区间制造密度） |
| ytkn | 中（模板家族，章节全部可选） | 模板 + 内容 | 一整套硬规则（不许编工具/指标/阈值） | 分块出素材 → 合成 | 强（空则省略、禁止 n/a） |
| audio-tldr | 低（3–7 条要点 + 可选时间轴） | 用户请求 + 模板 | "不确定就不写""不许编时间戳" | 分节 → 合并，明确不许写引言结论 | 强（条件章节） |
| AI-Video-Transcriber | 低（执行摘要） | 目标 + 长度区间 | "不许复述原文" | 分块摘要 + 合并 | 强（禁开场白/客套/装饰标题） |
| BibiGPT-v1 | 低（Summary + Highlights） | 模板两段 | "修正错别字" | 截断，基本无 | 弱 |
| LangChain MR | 无 | 无 | 无 | 标准 map-reduce | 无 |

两个可复用的结构性观察：

1. **做得好的项目，结构都落在"数据契约"或"可选章节"上，不落在"必须逐节填满"上。** ytkn 的每个 section 都写了 `required: false`，audio-tldr 的时间轴是条件触发，BiliSum 干脆只约束 JSON 字段。
2. **反编造靠的是"可省略"而不是"要完整"。** 所有硬规则最终都指向"没有依据就省略"，这与"完整记录所有细节"是直接冲突的——我们现有 `BASE_PROMPT` 第 1 条正是后者。

## 4. 关键问题：固定骨架 + 填内容，还是给目标让模型自己组织？

### 4.1 有对照实验证据的

| 证据 | 结论 | 对我们的含义 |
|---|---|---|
| [Chain of Density](https://arxiv.org/abs/2309.04269)（NewSum 2023） | 同一模型、同一长度，**迭代增密**比一次性 vanilla 提示词产出的人类偏好更高（100 篇 CNN/DM，中位偏好第 3 轮，实体密度约 0.15 vs 0.122） | "一次成稿 + 固定格式"不如"分轮加信息量"；密度是可以被约束出来的 |
| [Skeleton-of-Thought](https://arxiv.org/abs/2307.15337)（2023） | 先出骨架再并行填充：速度最高 2.39×，diversity / relevance 提升，但 **coherence / immersion 下降**；在写作类任务上表现最差，因为后文依赖前文 | 骨架适合"各点独立"的内容（清单、术语、工具），**不适合有论证链的章节详解** |
| [Plato](https://arxiv.org/abs/2402.12280) | 直接指出 SoT 的"子问题独立"假设在推理/编程类任务上不成立，会牺牲质量 | 我们的"逻辑轴 → 章节详解"正是强依赖结构，骨架化生成天然受损 |
| [Plan-guided summarization for narrative texts](https://arxiv.org/html/2504.09071v1/) | 在小模型上，细粒度规划与叙事式规划**都没有超过基线** | "先写提纲"不是银弹，效果依模型与任务而定，必须自己 A/B |
| [BookSum](https://arxiv.org/abs/2105.08209) | 长文的因果/时序依赖跨章分布，短文本那套摘要范式不成立，需要层级 | 合并阶段必须有"章级"锚点，否则必然丢章 |

### 4.2 产品侧的间接证据

- fabric 的作者明确写"用 Markdown 结构强调要做什么、按什么顺序做"，但它的 pattern 里**几乎没有"必须写满 7 个小节"这种约束**，最"重"的也只是数量区间。
- BiliSum 的 11 个预设全部是 goal + focus 两段自然语言，没有一个小节清单——而它是同赛道里工程完成度最高的。
- ytkn 把"结构"做到了极致（6 套模板），但每节都可省略，且规则第一条是"只用转写明确支持的信息，不确定就省略"。

### 4.3 结论

**都不是最优；最优是"最小结构契约 + 内容自由组织"。** 具体到 BiliNote：

- **保留为硬结构（数据契约）**：标题、`##` 章节 + 时间戳、术语/数字表（可为空）、末尾一句结论。这几项是产品功能依赖的（目录、跳转、截图定位、复习），必须稳定。
- **改成可选结构**：导语、"30 秒看懂"、"逻辑轴"、"行动建议"、"存疑"。有料才写，没料直接省略，并明确禁止"未提及""n/a""暂无"这类填充。
- **改成内容驱动**：章节数量与层级由视频结构决定，不预设"必须 N 章"。
- **加密度约束而非长度约束**：用"必须覆盖所有数字/专名/结论"这种可核对的清单替代"详细记录"这种形容词。
- **分块阶段禁止成稿**：只出素材（claims / numbers / quotes / terms + 时间戳），成稿只发生一次。

一句话：**骨架应该约束"输出契约"，不应该约束"叙事顺序"。**

## 5. 推荐的 3 个试验方案

> 三个方案共用一套 A/B 脚手架，可以依次验证，也可以并行跑（互相独立）。

### 方案 B1（先做，改动最小）：提示词减负

- **改什么**：`BASE_PROMPT` + `style_map`。把 7 个小节改成"3 个必需 + 4 个可选"，加入四条硬规则：不得编造、无依据则省略、禁止填充词、必须覆盖全部数字与专名；把"完整信息"改成"信息密度"。
- **不改什么**：分块、合并、缓存、前端全不动。
- **预期效果**：空话和"填空感"明显减少；重复段落仍可能存在（合并问题没治）。
- **工作量**：**S**（2 个文件、纯提示词；加 1 份人工对照样本即可验收）。

### 方案 B2（核心）：分块素材化 + 合并兜底

- **改什么**：
  1. 分块提示词改为"只提取素材"：`## 事实与结论` / `## 数字与专名` / `## 原文金句（带时间戳）` / `## 待确认`，并声明"后面会合并成稿，不要写导语和总结"（借 audio-tldr + ytkn）。
  2. `MERGE_PROMPT` 改为"按素材成稿"：允许重排、要求覆盖每个素材块、禁止新增。
  3. 代码兜底（借 BiliSum）：合并后校验章节时间戳覆盖区间、数字/专名召回率，低于阈值就用分块素材回填或重跑一次合并。
- **不改什么**：下载、转写、截图、前端。
- **预期效果**：直接消掉"每块一份导语"的重复；长视频丢章问题可量化。
- **工作量**：**M**（2 个提示词 + 1 个覆盖率校验函数 + 单测；`universal_gpt.summarize` 的 checkpoint 需要兼容新的两段式产物）。

### 方案 B3（效果上限最高，延迟翻倍）：两遍生成（提纲 → 成稿）

- **改什么**：第一遍只让模型输出"这份转写真实存在的提纲"（每条带时间戳，允许 5–15 条，不许凑数）；第二遍按提纲成稿，并要求"提纲之外不得新增章节"。
- **风险**：LLM 调用 ×2，首字延迟翻倍；流式输出体验需要重新设计（提纲阶段可以先推给前端当"目录预览"，反而可能是加分项）。
- **预期效果**：结构最贴内容，长文一致性最好；但 CoD 论文的收益来自"同长度下反复加密度"，两遍提纲不一定等价，**必须实测**。
- **工作量**：**M~L**（新增一次调用 + checkpoint/断点续跑适配 + 前端进度事件）。

### A/B 实验设计（同一篇转写、同一模型、不同提示词）

**样本（3 篇，覆盖不同结构强度）**

| 编号 | 内容 | 为什么选它 |
|---|---|---|
| T1 | 30–40 分钟中文技术教程 | 强步骤、有代码/参数，考验"术语与数字"和"行动" |
| T2 | 90 分钟中文播客/访谈 | 弱结构、口语多、观点密集，最容易暴露"填空式空话" |
| T3 | 45 分钟英文科普/商业分析 | 数字与专名多，考验英文专名保留与数字准确 |

**实验臂**

- **A**：现状 7 类型 × 3 档骨架（对照组）
- **B**：最小结构契约（3 必需 + 4 可选 + 禁填空 + 密度约束）
- **C**：自由组织（只给目标读者、用途、必保留信息类型、禁止项、长度区间）

**控制变量**

- 同一份 `*_transcript.json`（走现有转写缓存，[note.py](../backend/app/services/note.py#L289-L322)），确保输入逐字节一致。
- 同一模型、同一 temperature、同一 `max_tokens`、同一上下文预算。
- 时间戳 / 截图标记统一由代码注入，不写进提示词（否则测的是"模型会不会写标记"，不是笔记质量）。
- 合并策略固定：第一轮全部用单块（短转写）只测提示词；第二轮长转写统一换成方案 B2 的合并，再比较 A/B/C。
- 顺序随机、去标识，两位评审盲评。

**评分（三项，各 1–5 分 + 客观计数）**

1. **信息完整性**：事先从转写里人工标注 20 条"必保留信息"（事实/数字/结论/步骤）。分数 = 命中数 / 20 × 5；另记"章节时间戳覆盖率"。
2. **可读性**：两位评审盲评 1–5（结构是否跟随内容、衔接、有无重复段落、有无空话），报一致率（简单一致率或 Krippendorff's α）。
3. **有无编造**：逐条核对，统计"转写里找不到依据的断言"数量；另用正则抽取数字与英文专名，对比转写与笔记的**召回率 + 错误率**。
4. **辅助指标**：输出字数、重复 `##` 标题数、生成耗时与 token 消耗（只记录，不参与打分）。

**判定规则（先定，避免事后找理由）**

- 淘汰：完整性 < A 的 95%，或编造数 > A。
- 采纳：在淘汰线之上，可读性 ≥ A + 0.7 分。
- 若 B 与 C 差距 < 0.5 分：优先选 B（结构稳定、前端解析友好），并把 C 的自由度局部引入（例如允许章节数量浮动）。

**执行成本**：3 篇 × 3 臂 = 9 次生成；评审 9 份 × 2 人。转写全部复用缓存，成本主要是 LLM 调用，可忽略。

## 6. 现成「转写 → 笔记」服务 / Skill / MCP 能否直接接？

| 方案 | 类型 | 覆盖 | 许可证 | 接入成本 | 主要风险 | 结论 |
|---|---|---|---|---|---|---|
| [BibiGPT 托管 MCP](https://github.com/JimmyLv/bibigpt-skill)（`https://bibigpt.co/api/mcp`） | 托管 MCP + CLI | YouTube / B 站 / 播客 / 本地文件，章节 + 时间戳 + 导出 | 客户端 MIT，服务闭源 | 低（`claude mcp add` 一条命令） | 需账号与付费、请求出境、依赖第三方可用性、不可控的输出风格 | **只适合做"对照品"**，不适合作为默认链路 |
| [BiliSum](https://github.com/lycohana/BiliSum)（CLI + skill） | 本地全套 | B 站 / YouTube / 本地，含转写、摘要、思维导图、RAG | MIT | 中高（自带 ASR/下载/桌面运行时，等于第二套 pipeline） | 与现有后端职责重叠、双份维护 | **不接入，借设计** |
| [audio-tldr-skill](https://github.com/AugustusW/audio-tldr-skill) | Claude Skill | URL / 本地音视频，要点 + 摘要 | MIT | 低（单机 CLI） | 面向个人终端，不是服务端；无 B 站下载 | **可借提示词，不接入** |
| [keepongo/video-summarizer](https://github.com/keepongo/video-summarizer) | Agent Skill | B 站 / YouTube / 抖音 / 小红书 | **无许可证** | 低 | 无许可证 = 不可合规采用；质量不可控 | **不可用** |
| [mcp-server-youtube-transcript](https://github.com/kimtaeyoon83/mcp-server-youtube-transcript) / [mcp-youtube-transcript](https://github.com/jkawamoto/mcp-youtube-transcript) | MCP | 仅 YouTube 字幕 | MIT | 低 | 只给转写不生成笔记；YouTube 反爬导致不稳定；对 B 站无用 | **仅作补充转写通道** |
| [mcp-obsidian](https://github.com/MarkusPfundstein/mcp-obsidian) | MCP | 读写 Obsidian vault | MIT | 低 | 与"生成质量"无关 | **可做导出侧能力** |
| [anthropics/skills](https://github.com/anthropics/skills) | 官方 Skills 仓 | 文档 / 创意 / 开发 / 企业类 | Apache-2.0 | — | README 列出的 skill sets 里**没有视频转笔记 skill** | **无可复用** |

**结论**：生态里"能接"的和"值得接"是两回事。真正可落地的路径是**自研提示词层 + 借鉴第 2 节项目的提示词/流程设计**；MCP 只在"导出到 Obsidian / 补一条 YouTube 字幕通道"这种边缘位置有价值。

## 7. 参考链接

**项目**

- BiliSum — https://github.com/lycohana/BiliSum
- fabric — https://github.com/danielmiessler/fabric
  - youtube_summary — https://github.com/danielmiessler/fabric/blob/main/data/patterns/youtube_summary/system.md
  - extract_wisdom — https://github.com/danielmiessler/fabric/blob/main/data/patterns/extract_wisdom/system.md
- ytkn — https://github.com/aawhb/ytkn
- audio-tldr-skill — https://github.com/AugustusW/audio-tldr-skill
- AI-Video-Transcriber — https://github.com/wendy7756/AI-Video-Transcriber
- BibiGPT-v1 — https://github.com/JimmyLv/BibiGPT-v1
- bibigpt-skill（托管 MCP）— https://github.com/JimmyLv/bibigpt-skill
- LangChain summarization — https://python.langchain.com/docs/tutorials/summarization/
- booksum — https://github.com/salesforce/booksum
- WhisperX（词级对齐 / 说话人分离）— https://github.com/m-bain/whisperX
- anthropics/skills — https://github.com/anthropics/skills

**论文**

- From Sparse to Dense: GPT-4 Summarization with Chain of Density Prompting — https://arxiv.org/abs/2309.04269
- Skeleton-of-Thought — https://arxiv.org/abs/2307.15337
- Plato: Plan to Efficiently Decode — https://arxiv.org/abs/2402.12280
- Exploration of Plan-Guided Summarization for Narrative Texts — https://arxiv.org/html/2504.09071v1/
- BookSum — https://arxiv.org/abs/2105.08209
- Lost in the Middle — https://arxiv.org/abs/2307.03172

## 8. 不确定 / 未验证的点（避免被当成结论）

- 线上「7 类型 × 3 档深度」骨架的具体文本没有在本仓库快照中出现，本报告把它当作"任务背景描述的现状"来分析；方案 B1 的改法需要以线上实际提示词为准。
- star 数为 shields.io 四舍五入值，可能有 ±10% 偏差；BiliSum / ytkn 等项目更新很快，字段与文件名可能已变。
- 第 4 节的论文结论分别来自新闻摘要、问答、文学叙事等不同任务，**不能直接外推到"中文视频笔记"**；这正是需要自己做 A/B 的原因。
- 各项目的"效果"均无公开量化评测，本报告只描述其提示词与流程，不背书其输出质量。
