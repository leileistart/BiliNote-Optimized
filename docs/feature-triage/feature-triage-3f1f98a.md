# BiliNote 六项缺口重新判断

> 判断基准：`origin/integration/note-style-device` @ `3f1f98a`（集成分支最新提交的实际代码）
> 核查方式：`git fetch` 后建只读 worktree 读代码；未改代码、未合并分支、未开新功能
> 注意：工作区当前检出的 `726cbb6` 是该提交的祖先（落后 10 个提交），直接看工作区会看到旧提示词（截图 6/12 张）和旧投递页，不能作为判断依据

## 0. 一句话结论

六项里**只有 1 项真正必须做**（书面原文）；**2 项需要推翻原判断**（密度判定已大半程序化、Agent 调用能力已经具备）；**3 项可以等触发条件**（说话人分离、截图、手机推送）。

另外，他提过的「长访谈才写长」在 `3f1f98a` 已经落地（`duration_scale`，见 §5），不在这六项里，但说明这轮改动方向是对的。

| # | 六项 | 归类 | 代价 | 一句话依据 |
| --- | --- | --- | --- | --- |
| 1 | 书面原文（第二份产出） | **缺失且必须做** | 中 | 只有原始 ASR 侧栏与 80 字截断附录，没有第二份产物 |
| 2 | 说话人分离 | 可以往后放 | 大 | 全链路没有 speaker 字段，需引入独立 diarization；先用提示词止血 |
| 3 | 截图画面字段 | 可以往后放 | 小（短视频）/ 中（完整） | 链路完整，但提示词把上限写成 0；长视频没有画面字段 |
| 4 | 密度校验脚本 | 现有功能已覆盖（大半） | 小 | 字数预算、长度下限、实体覆盖、20 字去重、QA 都在流水线里 |
| 5 | Agent 命令行与 MCP | 现有功能已覆盖（能力层） | 小（CLI）/ 中（MCP） | REST + 投递令牌已可被任意 Agent 调用，缺的只是包装 |
| 6 | 手机端完成通知 | 可以往后放 | 小-中 | 手机页已能看状态与进度；他的场景是晚上在电脑前收笔记 |

---

## 1. 先回答要求核对的三处

### 1.1 阅读页「原文参照」与转写查看器：现在能做什么

**能做**

- 生成页有「原文参照」按钮，宽度足够时在右侧占 2/5 栏，与正文并排（`BillNote_frontend/src/pages/HomePage/components/MarkdownHeader.tsx:294-311`、`MarkdownViewer.tsx:348`、`MarkdownViewer.tsx:449-453`）。
- 查看器按「时间 + 文本」逐段列出，带片段数、总时长；点击段落只做高亮（`transcriptViewer.tsx:58-119`）。
- 数据来自任务结果的 `transcript.segments`（后端 `task_status` 成功时会原样带回 `result`，`backend/app/routers/note.py:798-817`）。

**不能做（这几条决定了它不算「第二份产出」）**

- 不能搜索、不能复制整段/全文、不能导出、不能编辑纠错；播放按钮被注释掉，`handleSegmentClick` 只设高亮（`transcriptViewer.tsx:46-49`、`:92`）。
- 只有「原始转写」一种形态，没有「原始 / 书面」切换。
- **从笔记库打开的归档笔记看不到原文**：文档详情接口不返回 segments（`backend/app/db/models/documents.py:22-46` 无该列，`backend/app/db/document_dao.py:112-135` 只拼 `content`），前端 `documentToViewTask` 拿 `doc.segments` 得到空数组（`BillNote_frontend/src/lib/workspace.ts:457-465`），于是 `hasTranscript` 为 false，按钮直接不出现（`MarkdownViewer.tsx:348`）。
- 白天手机投递、晚上回电脑从「笔记库」打开，正好落在上面这条：正文有，原文参照没有。

**Obsidian 里现在的「原文」是什么**

- 导出会在正文末尾追加「## 原片引用」：逐段列时间戳 + 跳转链接，但每段截断 80 字（`backend/app/services/knowledge_export.py:439-477`、`:180-182`）。
- 它是原始口水文本的索引，不是去口水的书面化原文；长访谈会产生很长一段低信息量附录。

### 1.2 旧版本里的截图能力还剩多少

| 环节 | 现状 | 证据 |
| --- | --- | --- |
| 前端「原片截图」选项 | 还在，但要求先开「视频理解」 | `NoteForm.tsx:624-628`；默认两者都关 `:127-129` |
| 勾选后强制下载视频 | 在 | `backend/app/services/note.py:507`、`:1176-1185` |
| 抽帧 + 拼网格缩略图 | 在（默认每 6 秒一帧、2×2 拼图） | `note.py:1199-1210`、`backend/app/utils/video_reader.py:155-185` |
| 网格图送多模态模型 | 在（仅视觉模型可用） | `backend/app/gpt/universal_gpt.py:85-103` |
| `*Screenshot-[mm:ss]` → ffmpeg 抽帧 | 在 | `note.py:1806-1817`、`:1820-1864`、`backend/app/utils/video_helper.py:31-54` |
| 静态目录托管 | 在 | `backend/main.py:180` |
| 失败占位图 | 在 | `reading.ts:39-47`、`NoteImage.tsx` |
| **提示词配额** | **0 张（三档全部归零）** | `backend/app/gpt/prompt.py:99-102`、`:108`/`:114`/`:120`；格式函数同样 0，`prompt_builder.py:164-169` |
| **长视频要点卡** | **没有画面字段，成稿不插图** | `long_video/` 下无 Screenshot 生成逻辑；`note.py:1690` 只透传 link |

补充事实：归零不是旧代码被删，而是 `b9de152`（prompt-v3）这轮改的。改前是 0 / 6 / 12 张三档，改后统一 0，注释写明理由是「长文卡片与短内容提示词都没有画面字段，写 >0 无法兑现」。

**结论：短视频链路约 90% 还在，只差「让模型愿意写标记」这一步；长视频链路是 0%，不是开关问题，是缺字段。**

### 1.3 手机投递页现在能不能看进度

**能**

- 页面就是手机优先的投递页（`backend/app/routers/capture.py:342`、`:828-837`），支持链接 + 笔记类型 + 深度 + 备注（`:420-437`）。
- 「最近投递」从服务端读，显示状态、阶段、百分比（`:573-592`，服务端 `capture_service.py:276-291`）。
- 「我提交过的」存在手机本地，每 5 秒调 `/api/tasks/batch_status` 刷新状态（`:661-687`、`backend/app/routers/tasks.py:91`）。
- 关掉页面再打开，服务端最近记录仍在；投递时会提示「重复链接已在队列」（`:711-722`）。

**不能**

- 看不了笔记正文，成功文案明确写「完成后可在电脑端查看笔记」（`:716`）。
- 没有主动推送；页面不开就不刷新。
- 只轮询「本次页面提交的 + 最近 8 条」，不能订阅全部历史任务。

---

## 2. 六项逐条判断

### 2.1 书面原文（第二份产出）

**现状证据**

- 生成结果只有一个 `markdown` + 一份转写（`note.py:581`）；转写是 ASR 原样，`TranscriptSegment` 只有 `start/end/text`（`backend/app/models/transcriber_model.py:5-16`）。
- 没有任何「清洗 / 书面化」步骤：`backend/app/gpt/prompt.py` 与 `long_video/prompts.py` 只服务总结稿；共享规则里的「去除无关内容」是对总结稿说的，不是对原文（`prompt.py:20-28`）。
- 阅读页只有原始转写侧栏（见 §1.1），归档后还看不到。
- Obsidian 导出只有一份 `.md`，原文部分是被截断的「原片引用」附录（`knowledge_export.py:439-492`）。
- 设计稿已经存在但没落地：`/trae/shared/agv2_.../note-output-v2/0001-docs-v2.patch` 里定义了 verbatim 轨道、`{task_id}.verbatim.md`、导出第二个文件、单独重试等；`3f1f98a` 代码里搜不到 `verbatim` / `书面原文`。

**归类：缺失且必须做。** 这是他明确说过的「笔记出来就是两份」，目前只兑现了半份：一份总结 + 一个只能当场看的原始转写。

**代价：中。**

- 要做：分块清洗（复用 `RequestChunker` 与 `long_video` 的章节边界）、第二产物落盘与状态、`task_status` 返回、阅读页第二个标签、Obsidian 第二文件 + 互链、失败不阻断主任务且可单独重试。
- 可复用：转写分段、任务缓存、分块器、导出管线、`extract_json`。
- 工作区边界：后端产出与导出是一个 PR，前端阅读与复制是另一个 PR，先定接口契约。

**验收建议（可直接写进需求）**

- 保留率 80%~90%（清洗后字数 / 原始转写字数），低于 80% 视为被压成摘要。
- 术语、数字、人名、产品名零丢失（复用 `coverage.py` 的抽取做自动比对）。
- 每段可按时间码回查原始分段；20 字连续重复为 0。
- 不得新增原文没有的过渡句、结论、因果；讲者说「我猜」不能写成「事实证明」。

**不做的后果**：他每晚仍只有一份总结；想引用原话只能开侧栏手选，或者去翻 `note_results/{id}.json`；Obsidian 里只有 80 字截断的口水附录，「回看与检索」这个第二用途等于没有。

---

### 2.2 说话人分离（两人对谈被合成一个人自述）

**现状证据**

- 数据结构没有 speaker：`TranscriptSegment(start/end/text)`、`TranscriptResult(language/full_text/segments/raw)`（`transcriber_model.py:5-16`）。
- 7 个转写/字幕入口全部只填 `start/end/text`：`transcriber/whisper.py:162`、`bcut.py:223`、`groq.py:63`、`kuaishou.py:87`、`mlx_whisper_transcriber.py:96`、`downloaders/bilibili_subtitle.py:79`、`youtube_subtitle.py:86`。
- 依赖里没有 pyannote / WhisperX / diarization 相关包（`backend/requirements.txt`）。
- 提示词里没有任何「说话人 / 归属」规则（`prompt.py`、`long_video/prompts.py` 均无）。
- 前端反而已经预留：`Segment.speaker?` 与徽标渲染（`transcriptViewer.tsx:13`、`:98-102`），笔记库归一化也读 `speaker`（`workspace.ts:236-251`）——UI 先行，数据缺失。

**归类：可以往后放（先做小止血）。**

**代价：大。** 需要独立 diarization 模型，与 faster-whisper 的时间轴对齐，处理 GPU/显存与 CPU 回退；平台字幕路径根本拿不到 speaker；提示词要改成「按人归属」，前端要能重命名/筛选；中文访谈里抢话、重叠段落的准确率还有不确定性。

**后放期间的止血（小）**：在共享规则里加一条——「转写没有说话人信息时，不得推断是谁说的，用中性表述（视频中提到 / 对方回应）；只有能逐字定位的原话才加引号，且不标注说话人」。这能先消掉「错误归属」这个最难受的点，且与已有设计稿口径一致（`docs-v2` 里写明「本期不做说话人分离，也不准模型猜说话人」）。

**不做的后果**：对谈类笔记读起来像单人自述，观点归属丢失；如果他拿笔记去引用，可能引错人。内容本身不丢，所以不是阻断性问题。

---

### 2.3 截图画面字段

**现状证据**：见 §1.2 的表。

- 不是「能力没了」，是 `b9de152` 把三档配额统一改成 0（`prompt.py:99-102`）。
- 短视频链路完整：下载 → 抽帧 → 网格 → 多模态 → 标记 → ffmpeg 截图 → 静态托管 → 失败占位。
- 长视频链路缺字段：章节卡只有 points/evidence/conclusion/quotes 等，没有「画面」；成稿也不插图（`long_video/`，`note.py:1690`）。
- 勾选「原片截图」实际还需要：视觉模型 + 全量下载视频 + 几十张网格图（每 6 秒一帧，2×2 拼一张），成本和等待时间都明显上升。
- 目前勾了也不会有任何截图，且页面没有提示——这是一个「选项撒谎」的问题。

**归类：可以往后放（但需要止血）。**

**代价**：恢复短视频截图 = 小（改配额 + 确认视觉模型可用；非多模态模型会直接报错，`universal_gpt.py:99-103` 有兼容分支但不是给图片用的）；把长视频也做对 = 中（章节卡加 visual 字段 + 成稿插图 + 成本控制）；完整能力算中。

**止血（小，二选一）**

- 隐藏/置灰「原片截图」，并写明「当前版本不生成截图」，用现有 `disabledReasons` 机制即可（`NoteForm.tsx:624-628`）。
- 或只给短视频恢复 1~3 张配额，长视频继续置灰。

**不做的后果**：教程、代码、UI 类视频的关键画面只能回看原片；更直接的是用户勾选后没有任何反馈，会认为功能坏了。对他「文本进 Obsidian」的主流程没有影响，反而少一堆附件要同步。

---

### 2.4 密度校验脚本（评分卡里的字数/时长/重复判定）

**已经程序化的部分**

| 判定 | 现状 | 证据 |
| --- | --- | --- |
| 字数 / 时长 | 每章字数区间 = 深度基准 × √(总时长/16min)（封顶 3×）× 章节时长占比，直接写进逐章提示 | `long_video/prompts.py:66-125`、`:337` |
| 长度下限 | 单章下限 = clamp(原文非空白字数 × 8%, 50, 300)，不够就重试 | `long_video/validation.py:44-49`、`:74-77`、`:200-203` |
| 空话识别 | 「本章无内容」等 7 类正则，命中即重试 | `validation.py:30-42`、`:196-198` |
| 实体覆盖 | 英文术语、引号术语、带单位数字至少命中一个 | `validation.py:92-96`、`:210-216` |
| 重复 | 连续 20 字重复判据，卡片合并时去重 | `long_video/text_utils.py:123-136`、`structured.py:408-415` |
| 结构 / 覆盖率 | 缺节、章节时间区间、失败章、主线条数、覆盖率低重跑并显式标注 | `long_video/pipeline.py:619-677`、`gpt/coverage.py:1-11`、`:42-47` |
| 条数上限 | 看点/清单/引用/术语表按档位限量 | `long_video/assembler.py:119-124` |

**还没程序化的部分**

- 成稿级「字数 vs 时长」的**上限/区间**校验：现在只有下限，模型写多长不会被拦。
- 跨章、成稿正文的重复率：20 字判据只在单张卡片内部用。
- 口水率（filler rate）与批量评测：仓库里没有 `eval_note.py`，`backend/samples/` 只有简报样例，没有 10 条固定评测样本。

**归类：现有功能已覆盖（大半），评分脚本不用单独立项。**

**代价：小。** 数据都在盘上（`artifacts/{task_id}/cards/*.json`、`note.md`、`qa.json`、`{task_id}_transcript.json`），复用 `repeated_span` / `text_utils`，写一个读产物的脚本 + 几条单测即可。

**建议**：不单独排期，随 §2.1 的书面原文一起做「最小自动指标」（保留率、字数比、20 字重复、术语/数字召回），作为那条需求的验收工具；完整五维评分卡等有固定样本再说。

**不做的后果**：用户侧没有直接损失；团队侧是每轮改提示词只能靠人眼判断「废话少了没」，回归不可证伪。此前评分卡（round2 4.40 分）就是人工评的。

---

### 2.5 Agent 命令行与 MCP

**现状证据**

- 仓库里没有 MCP、没有 CLI 包：全仓搜 `mcp` / `console_scripts` / `entry_points` 无命中；唯一命令行入口是启动器 `scripts/launch_bilinote.py:835-873`（argparse，只负责启动）。
- 但后端是一套完整的 REST：所有 router 挂在 `/api`（`backend/app/__init__.py:14-27`），核心接口无鉴权；CORS 放行 localhost / 扩展 / tauri（`backend/main.py:163-177`）。
- 投递接口本身就是「面向脚本 / 手机浏览器」设计的，用 Bearer 令牌（`routers/capture.py:1-16`、`:272`），还有批量状态 `GET /api/tasks/batch_status`（`routers/tasks.py:91`）和单任务结果 `GET /api/task_status/{id}`（`routers/note.py:777`）。
- 浏览器插件就是现成的「外部客户端」先例：直连 `localhost:8483` 调 `/api/generate_note`。

**归类：现有功能已覆盖（能力层），不用做。**

**代价**：CLI 小（封装三个接口即可，令牌复用手机投递的 `blc_` 令牌）；MCP 中（要定义工具、stdio server、错误码与鉴权映射）。

**说明**：严格说「MCP」这个东西不存在，但「让 codex / Claude Code 这类直接调用」在能力上已经成立——它们有 shell，就能 `curl` 投递并轮询结果。缺的是包装与文档，不是接口。

**不做的后果**：无法在 Agent 里用一句自然语言完成「把这个链接丢给 BiliNote 并等结果」；但可以用 curl、快捷指令、手机投递页替代。他本人当前的日流程（手机投递 → 晚上电脑收笔记）不需要它。

---

### 2.6 手机端完成通知

**现状证据**

- 手机投递页能看状态/阶段/百分比，5 秒轮询（`routers/capture.py:573-592`、`:661-687`）；关页再开能从服务端最近记录恢复。
- 没有任何推送通道：全仓无 `Notification` / `PushManager` / service worker；无 ntfy / Bark / Server酱。
- 唯一的 webhook 是知识库简报专用：只在每日/每周简报生成成功后推飞书/企微/钉钉，事件名 `knowledge.briefing`（`services/knowledge_webhook.py:1-16`、`:30-33`；触发 `knowledge_scheduler.py:182-192`），与单条笔记任务无关。
- 电脑端有页面内的完成提示（`NoteCompletionBar.tsx`、`TaskDock.tsx`），但不是系统通知。

**归类：可以往后放。**

**代价：小-中。** 复用现有 webhook 发群机器人是小；要接 Bark / ntfy / Server酱 并在任务完成点加事件、去重、配置页，是中。

**不做的后果**：白天投递后想知道跑完没有，得打开手机页或回到电脑；任务不会丢，只是少一个即时反馈。考虑到他一台电脑常开、晚上在电脑前收笔记，这个需求的实际价值最低。

---

## 3. 推荐顺序

1. **书面原文（必须）**：按已有 `docs-v2` 规格落地，范围先收敛到「清洗稿可看 + 可复制/导出」，再做 Obsidian 第二个文件与互链。后端先行，前端跟契约。
2. **两个止血（小，可与 1 并行）**：
   - 截图选项与产物对齐（隐藏或恢复短视频 1~3 张），消除「勾了没用」。
   - 提示词禁止猜说话人，消除「两人对谈写成一个人自述」的错误归属。
3. **按触发条件再启动**：
   - 长访谈成为主力内容，或出现引错人的反馈 → 做完整说话人分离。
   - 开始白天大量投递、且不总在电脑前 → 做手机推送。
   - 要把 BiliNote 接进 codex / Claude Code 的日常流程 → 加 CLI（先），MCP（后）。
   - 密度评分卡不单独立项，随第 1 项的验收补最小指标。

一句话：**先补齐「两份产出」，顺手把两个会让人不信任的开关修好，其余等真实触发。**

---

## 4. 他以为需要、实际可以先不做的

| 项 | 为什么可以先不做 |
| --- | --- |
| 手机完成通知 | 电脑常开、晚上在电脑前收笔记；手机页已能看到状态与进度，缺的只是「主动推」 |
| Agent CLI / MCP | REST + 投递令牌已经能被任何 Agent 调用；他本人不用 codex/Claude Code 的投递流程 |
| 完整评分卡脚本 | 字数/时长/重复/实体/空话的判定已经进了流水线，脚本只是内部评测工具 |
| 截图 | 文本进 Obsidian，截图反而增加附件管理与同步成本；先让选项不撒谎即可 |
| （不在六项里）长访谈才写长 | `3f1f98a` 已用 `duration_scale` 实现：16 分钟内不放大，更长按 √ 放大且封顶 3×（`long_video/prompts.py:75-92`，测试 `backend/tests/test_long_video_pipeline.py:727-762`） |

反过来，有两处他可能以为「已经有」，实际没有：

- 归档后的「原文参照」：从笔记库打开时按钮直接消失（文档接口不返回 segments）。
- Obsidian 里的「原文」：只是 80 字截断的原始口水附录，不是书面化原文。

---

## 5. 关键证据索引（均指 `3f1f98a`）

**转写与原文**

- `backend/app/models/transcriber_model.py:5-16`：segments 只有 start/end/text
- `backend/app/transcriber/whisper.py:162`、`bcut.py:223`、`groq.py:63`、`kuaishou.py:87`、`mlx_whisper_transcriber.py:96`
- `backend/app/downloaders/bilibili_subtitle.py:79`、`youtube_subtitle.py:86`
- `BillNote_frontend/src/pages/HomePage/components/transcriptViewer.tsx:9-14`、`:46-49`、`:92`、`:98-102`
- `BillNote_frontend/src/pages/HomePage/components/MarkdownHeader.tsx:294-311`
- `BillNote_frontend/src/pages/HomePage/components/MarkdownViewer.tsx:348`、`:418-421`、`:449-453`
- `backend/app/db/models/documents.py:22-46`、`backend/app/db/document_dao.py:112-135`
- `BillNote_frontend/src/lib/workspace.ts:236-251`、`:457-465`
- `backend/app/services/knowledge_export.py:439-492`、`:180-182`
- `backend/app/routers/note.py:581`、`:777-817`

**截图**

- `backend/app/gpt/prompt.py:99-102`、`:108`、`:114`、`:120`
- `backend/app/gpt/prompt_builder.py:164-169`
- `backend/app/services/note.py:507`、`:1176-1210`、`:1690`、`:1806-1864`
- `backend/app/utils/video_reader.py:155-185`、`backend/app/utils/video_helper.py:31-54`
- `backend/app/gpt/universal_gpt.py:85-103`
- `BillNote_frontend/src/pages/HomePage/components/NoteForm.tsx:127-129`、`:624-628`
- `BillNote_frontend/src/pages/HomePage/components/note-reading/reading.ts:39-47`
- `backend/main.py:180`

**密度与校验**

- `backend/app/services/long_video/prompts.py:66-125`、`:337`、`:342`
- `backend/app/services/long_video/validation.py:30-49`、`:74-77`、`:92-96`、`:177-246`
- `backend/app/services/long_video/text_utils.py:123-136`、`structured.py:408-415`
- `backend/app/services/long_video/pipeline.py:619-677`
- `backend/app/services/long_video/assembler.py:119-124`
- `backend/app/gpt/coverage.py:1-11`、`:42-47`
- `backend/tests/test_long_video_pipeline.py:716-762`、`:930-954`

**Agent / API**

- `backend/app/__init__.py:14-27`、`backend/main.py:163-177`
- `backend/app/routers/capture.py:1-16`、`:272`
- `backend/app/routers/tasks.py:91`、`backend/app/routers/note.py:777`
- `scripts/launch_bilinote.py:835-873`

**手机与通知**

- `backend/app/routers/capture.py:342`、`:420-449`、`:573-592`、`:661-687`、`:711-722`、`:828-837`
- `backend/app/services/capture_service.py:276-291`
- `backend/app/services/knowledge_webhook.py:1-16`、`:30-33`
- `backend/app/services/knowledge_scheduler.py:182-192`
- `BillNote_frontend/src/components/NoteCompletionBar.tsx`、`TaskDock.tsx`

**设计稿（未落地，可复用）**

- `/trae/shared/agv2_5989ab6d8cc11ca447c8cb5cfb8cd59a591ce3d5/note-output-v2/0001-docs-v2.patch`：verbatim 轨道、块切分、第二文件、导出与重试的设计
