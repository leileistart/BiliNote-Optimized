# 真实机器诊断：B 站字幕未抓到 / 转写质量 / 长视频合并

> 诊断对象：Windows 一台真实机器上的 BiliNote 安装目录产物
> 材料：`data/`（2 个文件）、`note_results/`（4 个任务，含 artifacts）、`app.log`（2570 行，覆盖 2026-12-18 11:57 ～ 2026-12-21 17:17）
> 结论性质：只做诊断，未改动任何代码。所有结论均给出日志行号、文件路径、时间戳与原文片段。

---

## 0. 结论速览

| 问题 | 结论 | 关键证据 |
| --- | --- | --- |
| B 站字幕为什么没抓到 | **请求了正确的字幕列表接口，但请求没带 Cookie，接口返回空字幕列表**；代码判定逻辑正确，不存在“返回了被解析丢了” | `app.log` 第 1 行、第 1003 行 Cookie 未配置；第 1051–1052 行等 6 次“没有可用字幕轨”；全仓库无 `aisubtitle` 请求代码 |
| 有没有请求 AI 字幕 | **从未请求 AI 字幕内容地址**（`aisubtitle.hdslb.com` 全仓库 0 命中、日志 0 命中）；AI 字幕只能经 `x/player/wbi/v2` 的 `subtitles[].subtitle_url` 间接拿到，而该列表为空 | `backend/app/downloaders/bilibili_subtitle.py:79-91`；日志中无 `subtitle_url` 缺失分支日志（第 153 行） |
| 转写原文是否可用 | **可用**。90 分钟那场 3399 段 / 27127 字 / 5561 秒 ≈ 293 字/分钟，时间戳连续无缺失；仅播客任务末尾有 1 处 Whisper 幻觉循环 | `note_results/56e742db-..._transcript.json`；`6b7d35a2-..._transcript.json` 末段 |
| 长视频合并是否丢信息 | **主线主题没丢，但有 3 处实质降级**：两个任务的各 1 章要点卡生成失败退化为原文摘录；1 次成稿文案生成失败走确定性兜底 | `app.log` 第 2146、2161、2312 行；`artifacts/*/manifest.json`、`qa.json`、`cards/chapter_08.json`、`cards/chapter_09.json` |
| 文件结构是否与代码预期一致 | **部分不一致**：转写缓存不在 `data/` 而在 `note_results/{task_id}_transcript.json`；截图是平铺 `screenshot_NNN_<uuid>.jpg`，**没有** `static/screenshots/{task_id}/` 目录 | `backend/app/services/note.py:56-58`、`1176-1180`；`backend/app/utils/video_helper.py:26` |

---

## 1. B 站字幕为什么没抓到

### 1.1 每次任务的字幕流程时间线（app.log 原文）

本次日志里共有 **3 个 B 站任务、6 次字幕尝试**（每个任务各触发 2 次），全部失败：

| 任务 | bvid | 第 1 次尝试 | 第 2 次尝试 | 日志原文 |
| --- | --- | --- | --- | --- |
| `f6e7511b-8572-4ba3-89ca-8374fbb0f767` | `BV1LpCQzhE5o` | `15:43:52` | `15:44:06` | 第 1051–1053 行 |
| `56e742db-d5fd-4871-af39-e50ac6100b25` | `BV1bqCkzFEWJ` | `15:56:06` | `15:56:55` | 第 1294–1296 行 |
| `85d5605f-d5f3-40b3-ba73-20e36e8c6c5b` | `BV1bqCkzFEWJ`（同一视频重跑，带 `p=1`） | `17:11:12` | `17:12:07` | 第 2229–2231 行 |

以 90 分钟那场为例，原文（`app.log` 第 1294–1296 行）：

```
2026-12-21 15:56:06 [INFO] app.downloaders.bilibili_subtitle - 非分 P 或 p 无效: bvid=BV1bqCkzFEWJ 取第 1 集 cid=44411783080
2026-12-21 15:56:07 [INFO] app.downloaders.bilibili_subtitle - BV1bqCkzFEWJ (cid=44411783080) 没有可用字幕轨
2026-12-21 15:56:07 [INFO] app.downloaders.bilibili_downloader - B站视频 BV1bqCkzFEWJ 没有可用字幕
```

`15:56:55`–`15:56:56` 又完整重复了一遍（`app.log` 第 1306–1309 行），原因是 `NoteGenerator.generate()` 先在第 312 行做一次字幕尝试，拿到 `None` 后走音频转写分支，`_get_transcript()`（`backend/app/services/note.py:951-952`）又尝试了一次。**同一次任务对同一接口打了两次请求**，无缓存、无复用，属于可优化点，但不是本次失败原因。

### 1.2 实际请求了哪个接口、有没有带 Cookie

代码路径 `backend/app/downloaders/bilibili_subtitle.py`：

| 步骤 | 接口 | 代码位置 |
| --- | --- | --- |
| 1 | `GET https://api.bilibili.com/x/web-interface/view?bvid=...&p=N` 取 cid | 第 49–77 行 |
| 2 | `GET https://api.bilibili.com/x/player/wbi/v2?bvid=...&cid=...` 取字幕轨列表 | 第 79–91 行 |
| 3 | `GET <subtitle_url>` 取字幕 JSON body | 第 119–126 行 |

**Cookie 是否带上**由第 38–47 行决定：

```python
self._cookie = CookieConfigManager().get("bilibili") or ""
...
if self._cookie:
    h["Cookie"] = self._cookie
```

也就是 **Cookie 为空时，请求头里连 `Cookie` 字段都不会有**，不会带 `SESSDATA`。而日志给出两次明确证据，说明 `CookieConfigManager().get("bilibili")` 返回空：

```
第 1 行    2026-12-18 11:57:32 [WARNING] app.downloaders.bilibili_downloader - B站 Cookie 未配置，下载可能失败
第 1003 行 2026-12-21 15:41:57 [WARNING] app.downloaders.bilibili_downloader - B站 Cookie 未配置，下载可能失败
```

这两行来自 `backend/app/downloaders/bilibili_downloader.py:37`（`_write_netscape_cookie_file()` 中 `if not self._cookie` 分支）。**整份 2570 行日志里没有任何一条**

```
已生成 B站 Netscape Cookie 文件: ... (条目: N)
```

（该日志在 `bilibili_downloader.py:47`，只在 Cookie 非空时打印）。因此可以确定：**从 12-18 到 12-21 三个任务，B 站 Cookie 始终没有配置**，所有 B 站请求都是游客态。

`CookieConfigManager` 的存储位置是 `config/downloader.json`（`backend/app/services/cookie_manager.py:7`），本次上传里没有这个文件，与“Cookie 从未写入”一致。

### 1.3 日志里的判断依据：是“接口没返回”还是“返回了但被判成没有”

`bilibili_subtitle.py` 有三个互斥的失败出口，日志文案不同：

| 出口 | 代码 | 日志文案 | 本次是否出现 |
| --- | --- | --- | --- |
| 字幕列表为空 | 第 146–149 行 | `{bvid} (cid=...) 没有可用字幕轨` | **出现 6 次** |
| 列表非空但选中的轨没有 `subtitle_url` | 第 151–154 行 | `{bvid} 字幕轨存在但没有 subtitle_url（可能未登录、需要 SESSDATA cookie）` | **0 次** |
| 字幕 JSON body 为空 / 段解析为空 | 第 157–173 行 | 无专属日志，直接返回 `None` | 0 次（且不会有第 176 行成功日志） |
| 接口返回非 0 code | 第 87–89 行 | `player API 返回错误: code=..., msg=...` | **0 次** |
| 取 cid 失败 | 第 60–62 行 | `view API 返回错误: code=...` | **0 次** |

结论：`x/web-interface/view` 正常返回了 cid（`cid=44411783080`、`cid=44434919379` 都拿到了），`x/player/wbi/v2` 也没有报错（说明 `code == 0`），但 `data.subtitle.subtitles` 这个数组是**空数组**。

因此判断依据是 **“接口没返回字幕轨”**，不是 **“返回了但被我们判成没有”**。`_pick()`（第 93–111 行）的空列表保护（第 95–96 行）直接返回 `None`，没有进入优先级筛选逻辑，也就不存在选错轨的可能。

### 1.4 是“没请求”还是“请求了没解析”：必须分清的两个层面

- **字幕列表接口：请求了。** 6 次全部打到了 `api.bilibili.com/x/player/wbi/v2`，且拿到了 `code=0` 的正常响应（无错误日志）。
- **AI 字幕内容接口：从未请求。** 全仓库检索 `ai_subtitle` / `aisubtitle`：**0 命中**（`backend/` 与 `BillNote_extension/` 均无）。日志里也 0 命中。B 站 AI 字幕在代码里只有一条获取通路——从 `x/player/wbi/v2` 返回的 `subtitles[]` 里挑一条 `lan=ai-zh`，再 `GET` 它的 `subtitle_url`（第 156–157 行）。**列表为空 ⇒ 根本没有 `subtitle_url` 可请求 ⇒ 一次都没有访问过 AI 字幕 CDN。**
- **解析层面：没有问题证据。** 若真拿到 JSON body，第 162–173 行逐条构造 `TranscriptSegment` 并跳过空文本，失败会是 `segments` 为空返回 `None`，不会打出“没有可用字幕轨”。

一句话：**我们是“请求了字幕列表接口，但因为游客态，B 站没下发 AI 字幕轨，于是连 AI 字幕内容都没机会请求”，既不是“完全没请求”，也不是“请求到了没解析”。**

补充：`backend/app/downloaders/bilibili_downloader.py:187-267` 还有一条 yt-dlp 兜底（`writeautomaticsub`），日志第 1053/1296/2231 行的“B站视频 ... 没有可用字幕”就是它返回的。但该路径的 ydl_opts 设了 `'quiet': True`（第 206 行），**yt-dlp 的 `Subtitles are only available when logged in` 这类告警会被直接吞掉**，所以日志里看不到它，也不能拿“没看到这句”来反证 yt-dlp 尝试成功。

### 1.5 抽样 2~3 个 bvid 说明

**样本 A：`BV1LpCQzhE5o`（16 分钟教育论坛，`f6e7511b`）**

```
15:43:52 非分 P 或 p 无效: bvid=BV1LpCQzhE5o 取第 1 集 cid=44434919379   ← view API 成功
15:43:52 BV1LpCQzhE5o (cid=44434919379) 没有可用字幕轨                    ← subtitles[] 为空
15:43:53 B站视频 BV1LpCQzhE5o 没有可用字幕                                ← yt-dlp 兜底也空
```
→ 兜底转写拿到 50 段 / 5409 字，口播内容完整（见第 2 节），说明**音频与转写本身没问题**；但“画面里有硬字幕”与“平台下发字幕轨”是两件事，前者无法从日志判断，后者已确定为空。

**样本 B：`BV1bqCkzFEWJ`（90 分钟直播，`56e742db`，15:56）**

```
15:56:06 非分 P 或 p 无效: bvid=BV1bqCkzFEWJ 取第 1 集 cid=44411783080
15:56:07 BV1bqCkzFEWJ (cid=44411783080) 没有可用字幕轨
15:56:07 B站视频 BV1bqCkzFEWJ 没有可用字幕
```

**样本 C：`BV1bqCkzFEWJ`（同一视频重跑，`85d5605f`，17:11，URL 带了 `?p=1`）**

```
17:11:12 分 P 视频: bvid=BV1bqCkzFEWJ p=1 共 1 集, 取第 1 集 cid=44411783080
17:11:12 BV1bqCkzFEWJ (cid=44411783080) 没有可用字幕轨
17:11:15 B站视频 BV1bqCkzFEWJ 没有可用字幕
```
→ 同一个 cid、同样结果，说明不是分 P 取值错误，也不是偶发抖动；`15:56` 与 `17:11` 相隔 75 分钟两次都空，**排除“接口超时/单次失败”**，指向稳定的鉴权态问题。

### 1.6 有 Cookie 未配置的迹象吗？有，而且是硬证据

1. 两次进程启动即告警（`第 1 行`、`第 1003 行`），发生在任何任务之前，说明 Cookie 存储在**应用启动时就是空的**；
2. 全程没有 `已生成 B站 Netscape Cookie 文件` 日志，说明运行期间也没人写入 Cookie（前端「设置 / Cookie」写入后，下一次下载器实例化会打印该行）；
3. `bilibili_subtitle.py` 的请求头在 Cookie 为空时**根本不构造 `Cookie` 字段**，因此这 6 次请求都是匿名请求，AI 字幕（需登录态）必然不下发；
4. `data/` 里没有 `config/` 目录（Cookie 落盘位置 `config/downloader.json` 缺失），与 1、2 相互印证。

### 1.7 不能 100% 断定的部分（建议字幕修复任务先补日志）

日志没有记录 `x/player/wbi/v2` 的响应体，也没有记录请求 URL 的完整 query，因此下面两点只能列“可能”，不能当结论：

- `_list_subtitles()` 只传了 `bvid`、`cid`（第 82 行），**没有 `aid`，也没有 wbi 签名（`w_rid`/`wts`）**。真实 B 站上未签名的 wbi 接口有概率返回 `code=0` 但 `data.subtitle.subtitles` 为空，也可能返回 `-403`（本次无 `-403` 日志）。若仅靠 Cookie 补上后仍为空，需要优先排查这一点。
- yt-dlp 兜底因 `quiet: True` 吞掉了告警，无法判断它是“没找到字幕”还是“被登录墙拦住”。

**给字幕修复任务的最小验证顺序**：配好 Cookie 后重跑同一 bvid，观察 ①是否出现 `字幕轨存在但没有 subtitle_url`（说明列表回来了但鉴权不足）；②是否出现 `B站直拉字幕成功: ... lan=ai-zh`；③若列表仍为空，补 `aid` + wbi 签名再试。

---

## 2. 转写原文质量

### 2.1 先纠正文件位置：`data/` 里没有转写 json

本次上传的 `data/` 只有 2 个文件：

```
data/safe_mode.json   173 B   {"active": false, "reason": "用户手动重新启用 GPU", "deactivated_at": "2026-12-18 12:01:28", ...}
data/session.lock     120 B   {"pid": 113244, "started_at": "2026-12-21 15:42:22", "graceful": false}
```

**没有任何转写 json、没有音频、没有 config 目录。** 原因有三：
1. 转写缓存按代码约定写在 `NOTE_OUTPUT_DIR`（默认 `note_results`），见 `backend/app/services/note.py:288-290`；
2. 音频 mp3 在任务成功后由 `events.handlers` 清理，日志可见：
   ```
   第 1065 行 2026-12-21 15:44:29 starting cleanup temp files ：D:\Users\Administrator\AppData\Local\BiliNote\data\BV1LpCQzhE5o.mp3
   第 1067 行 2026-12-21 15:44:29 删除文件：D:\Users\Administrator\AppData\Local\BiliNote\data\BV1LpCQzhE5o.mp3
   ```
3. `data/` 只承担“运行期临时音频 + 会话锁 + 安全模式标记”。

**转写原文真实路径**：`note_results\{task_id}_transcript.json`（Windows 绝对路径 `D:\Users\Administrator\AppData\Local\BiliNote\note_results\{task_id}_transcript.json`）。

### 2.2 四份转写文件的指标

| 任务 | 来源 | 文件 | 段数 | 字数 | 时长 | 字/分钟 | 时间轴连续性 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `56e742db` | B 站 90 分钟直播（土豆姐） | `56e742db-..._transcript.json` | 3399 | 27127 | 5561 s（92 分 41 秒） | **293** | 0.3 → 5556.2，最大空隙 5.8 s（5438.5 s 处） |
| `85d5605f` | **同一视频重跑** | `85d5605f-..._transcript.json` | 3399 | 27127 | 5561 s | 293 | 同上（两文件 md5 完全一致：`6a7d926f...`） |
| `6b7d35a2` | 小宇宙播客 113 分钟 | `6b7d35a2-..._transcript.json` | 5327 | 35211 | 6816 s（113 分 36 秒） | 309 | 0 → 6786.1（正文结束），之后有 19.3 s 空隙 + 幻觉尾巴 |
| `f6e7511b` | B 站 16 分钟论坛 | `f6e7511b-..._transcript.json` | 50 | 5409 | 958.7 s（15 分 58 秒） | 339 | 0 → 958.5，无空隙 |

实际使用的转写模型（来自 `*.status.json` 的进度事件，而非启动日志里的 `model_size=tiny`）：

```
{"ts": "2026-12-21T15:57:05+08:00", "message": "加载转写模型 large-v3-turbo（首次会慢一些）"}
```

### 2.3 是不是干净的逐段文本 / 有没有幻觉循环

- **90 分钟那场（56e742db / 85d5605f）：干净。** 逐段文本语义连贯，无空白段（0 个空 segment），连续重复仅 5 处且都是真实口语（`是的`、`好的`、`对`、`我们来做一些问答吧`），不存在整句循环；最高频 12 字串的出现次数是 1（说明没有复读现象）。样例：
  ```
  1501.0  背后的思维模型是一样的
  1503.6  我不希望你在我的视频里
  1505.6  添加大量文字
  ...
  5555.4  拜拜
  ```
  结尾 `5555.4 拜拜` 与 5561 s 时长吻合，说明尾部没有被截断。
- **16 分钟论坛（f6e7511b）：干净但分段偏粗。** 50 段覆盖 958 秒，平均段长 19.1 s（最长 30.0 s），属于整段口播合并，不影响内容完整性，但**字幕/时间戳粒度不适合做精细跳转**。
- **113 分钟播客（6b7d35a2）：正文干净，尾部有 Whisper 幻觉。** 正常内容在 `6786.1` 秒以“拜拜”结束，随后出现 **19.3 s 空白 + 3 次完全相同的幻觉句，且时间戳越过真实时长**：
  ```
  6784.9  6786.1  拜拜
  6805.4  6806.8  优优独播剧场——YoYo Television Series Exclusive
  6806.8  6810.2  优优独播剧场——YoYo Television Series Exclusive
  6810.2  6840.1  优优独播剧场——YoYo Television Series Exclusive
  ```
  `raw.duration = 6816.3`，而最后一段 end = 6840.1，**超出真实时长 23.8 s**。这是典型的“静音/片尾音乐段被 Whisper 用训练集高频串补空”的幻觉，会让后续章节切分多出一个假章节（见第 3 节）。

### 2.4 90 分钟那场的字数/时长匹配

- 27127 字 ÷ 92.68 分钟 = **293 字/分钟**，落在中文口播 200–300 字/分钟的正常区间**上沿**，不存在“明显低于 200 导致丢内容”的情况；
- 时间轴从 0.3 s 到 5556.2 s，没有大段缺失（>2 s 的空隙只有 4 处，最大 5.8 s，属于正常换气/静音）；
- 转写耗时 `15:56:56` → `15:59:30`（约 2 分 34 秒完成 92 分钟音频，GPU + large-v3-turbo 合理）。

**结论：四份转写原文全部可用**，唯一质量缺陷是播客末尾约 34 秒的幻觉尾巴（会在第 3 节被当成第 10 章）。

---

## 3. 长视频合并有没有丢信息

### 3.1 先回答“结果 json 里有没有保留逐章摘要、章节卡”

**没有。** `note_results/{task_id}.json` 只有三个顶层键：

```
56e742db-d5fd-4871-af39-e50ac6100b25.json
  top keys: ['markdown', 'transcript', 'audio_meta']
  markdown 13785 字 / transcript.segments 3399 段 / audio_meta 含 title、duration、video_id
```

同理 `6b7d35a2-...json`（24908 字）、`f6e7511b-...json`（5323 字）。**章节卡、章节摘要、思维主线、QA 全部不在结果 json 里**，只在 `note_results/artifacts/{task_id}/`：

```
artifacts/{task_id}/
├── manifest.json          # status/chapter_count/failed_chapters/llm_calls
├── outline.json           # 分章结果（10 章，含 gist、terms、start/end）
├── cards/chapter_01..10.json   # 逐章要点卡（points/evidence/conclusion/terms/numbers/status）
├── threads.json           # 贯穿主线
├── composition.json       # 一句话结论 / 亮点 / 行动
├── qa.json               # 结构质检结果（passed、coverage_ratio 等）
├── transcript.json        # 该任务转写副本
├── note.md                # 成稿（与 {task_id}_markdown.md 完全一致）
└── bodies/.signature      # 只有签名文件，没有任何正文分片
```

另外：`{task_id}_markdown.md` 与 `artifacts/{task_id}/note.md` **字节级一致**；与结果 json 里的 `markdown` 字段**差一行**——结果 json 多了首行 `> 来源链接：https://www.bilibili.com/video/BV1bqCkzFEWJ/?buvid=...`（90 分钟任务实测 13346 vs 13785 字，diff 只有这 1 行 + 空行）。

### 3.2 逐章“原文 → 成稿”压缩比（定位丢信息的位置）

| 章节 | 90 分钟（56e742db）原文/成稿 | 90 分钟重跑（85d5605f） | 播客（6b7d35a2） |
| --- | --- | --- | --- |
| ch1 | 718 → 851（1.19） | 718 → 774 | 3383 → 1288（0.38） |
| ch2 | 2220 → 1118（0.50） | 2220 → 1050 | 3543 → 1300（0.37） |
| ch3 | 2448 → 982（0.40） | 2448 → 808 | 3567 → 1076（0.30） |
| ch4 | 5603 → 1160（0.21） | 5603 → 938 | 3581 → 1333（0.37） |
| ch5 | 1823 → 1115（0.61） | 1823 → 1095 | 3603 → 1261（0.35） |
| ch6 | 3557 → 1169（0.33） | 3557 → 1366 | 3653 → 1078（0.30） |
| ch7 | 3894 → 1020（0.26） | 3894 → 1024 | 3556 → 1282（0.36） |
| ch8 | 4281 → 892（0.21） | 4281 → 1236 | **7079 → 175（0.02）** |
| ch9 | 2175 → 1014（0.47） | **2175 → 152（0.07）** | 3126 → 1685（0.54） |
| ch10 | 408 → 1200（2.94） | 408 → 717 | 120 → 697（5.81） |

正常的“摘要压缩”在 **0.2–0.6** 之间；出现 **0.02 / 0.07** 的两处就是丢内容的地方。

### 3.3 三处实质降级（含日志与产物证据）

**① `6b7d35a2` 第 8 章要点卡生成失败（占视频 22.8 分钟，约 20% 体量）**

```
app.log 第 2146 行
2026-12-21 17:04:51 [WARNING] app.services.long_video.pipeline - [long_video] 第 8 章要点卡生成失败：模型返回为空，无法解析 JSON
```

产物侧：`artifacts/6b7d35a2-.../cards/chapter_08.json` 只有 1577 B，`"status": "failed"`、`"error": "模型返回为空，无法解析 JSON"`；`manifest.json` 记为 `"status": "partial"`, `"failed_chapters": [8]`。

成稿侧：`6b7d35a2-..._markdown.md` 第 197 行起直接退化为原文碎片 + 免责提示：

```
### 8. 都是一千曝光 对 你先想 加起来十万曝光… [1:19:46–1:42:35]

> 注意：本章要点卡生成失败，以下为转写摘录，可稍后只重跑该章节。

**本章论点**

- 都是一千曝光
- 加起来十万曝光
- 平台会给你激励
- 一个平台有激励
```

第 8 章共 7079 字原文，成稿只剩 175 字，**该 22.8 分钟里的论证、例子、数字全部丢失**，只剩 4 个残句和 3 条引文。

**② `85d5605f` 第 9 章要点卡生成失败（90 分钟视频重跑）**

```
app.log 第 2312 行
2026-12-21 17:17:19 [WARNING] app.services.long_video.pipeline - [long_video] 第 9 章要点卡生成失败：模型返回为空，无法解析 JSON
```

`artifacts/85d5605f-.../cards/chapter_09.json` 只有 965 B / `status: failed`；`manifest.json` 为 `"failed_chapters": [9]`；`qa.json` 为 `"passed": false`, `"cards": {"expected": 10, "ok": 9, "failed": [9], "regenerated": [1,2,3,4,5,6,7,8,10]}`。成稿第 9 章 2175 字原文 → 152 字。

> 注意：**同一份转写（md5 相同）在 15:56 那次 ch9 是好的（2175→1014），17:11 这次坏了**。说明丢内容与转写质量无关，是**单章 LLM 调用不稳定（返回空）**造成。

**③ `6b7d35a2` 成稿文案生成失败，走确定性兜底**

```
app.log 第 2161 行
2026-12-21 17:06:02 [WARNING] app.services.long_video.pipeline - [long_video] 成稿文案生成失败，使用确定性兜底：无法从模型输出中解析 JSON：{ "one_line_conclusion": "Astra 6.3 把 build 变便宜，…
```

`artifacts/6b7d35a2-.../composition.json` 的 `"status": "fallback"`。表现是成稿开头的 `## 本期看点` 变成了 6 条“本章结论式”句子（第一条就是完整的单章结论，与前言的“一句话结论”重复），而非常规的多角度亮点：

```
## 一句话结论
Astra 6.3 在内容生产上出现能力跃迁：3D 生成达到 one-shot，……参考方式应从图片/视频迁移到…   ← 结尾被截断为省略号

## 本期看点
- 一旦使用 Astra 6.3 这类“A 级”模型，野心会被释放……
- 有实践者让 agent 去做增长：agent 自己调研要提哪些外链……
```

### 3.4 抽查 3 个章节：关键事实有没有进最终稿

**抽查 1：90 分钟 ch6「确定性 / 评估 / 可观测性」（43:21–55:38）**

原文（`56e742db` 转写）：讲到“规则、技能、agentsMD 必须可重复”“大模型作为评判者”“不做事就要重跑评估”“cloudflare 规则监控敏感路径”“10% 用户崩溃触发可观测性循环”。
成稿（`56e742db-..._markdown.md` 第 143 行起）逐条覆盖，且保留了可核对的细节：

```
- 评估可以理解为对规则、技能或 agentsMD 的测试，最流行的方法之一是大模型作为评判者……
- 作者举例说，如果发布后观察到 10% 的用户出现应用崩溃，这就是一种可观测性触发机制……
- 作者提到自己有 Cloudflare 规则监控敏感路径，异常时触发云端智能体调查可观测性日志……
```

**抽查 2：90 分钟 ch8「工具迷恋 / 先做产品再做工厂」（1:09:05–1:22:51）**

原文提到“在 Obsidian 和 Notion 之间每年换一次”“剧会一口气看 12 小时”“完成度 80%/85% 就发布”。成稿第 189 行起保留了 Obsidian/Notion、12 小时、80%、85%，只省略了“Netflix 韩国相亲节目”这一段闲聊（属合理删减）。**关键事实进入成稿**。

**抽查 3：播客 ch8（失败章节）**
原文 7079 字里关于“月涨 10 万粉 / 每个视频 1000 曝光 / 100 个视频 / 2027 年十倍 / 45 秒 AI 稿”等内容，成稿只剩 `都是一千曝光`、`加起来十万曝光`、`平台会给你激励`、`一个平台有激励` 4 条残句和 3 条引文，**论证链与数字语境全部丢失**。

### 3.5 合并结论

- **章节覆盖率没问题**：三份长稿的 `outline.json` 都是 10 章、`qa.json` 的 `segment_coverage_ratio = 1.0`（3399/3399 段全覆盖），成稿 `###` 小节数与章数一一对应（播客多 2 个 `###` 是“关键术语/关键数字”子标题）。
- **主线和主题没丢**：10 章标题全部出现在成稿里，`threads.json` 的 6 条主线与成稿“贯穿主线”一致。
- **但有 3 处“结构性丢内容”**：单章要点卡返回空 → 该章退化为原文碎片（播客 ch8 覆盖 22.8 分钟、90 分钟视频重跑的 ch9 覆盖 7.9 分钟）；成稿文案 JSON 解析失败 → 走确定性兜底（开头看点质量下降）。
- **另有 1 处“噪声进入成稿”**：播客 ch10 就是 Whisper 幻觉句，被当成正式章节写入（697 字），且章节导航里也列出：
  ```
  10. [1:53:25–1:54:00] 优优独播剧场——YoYo Televisi… — 优优独播剧场——YoYo Television Series Exclusive 优优独播剧场…
  ```
- **章节标题质量偏低**（非丢内容，但影响可读性）：标题直接截取转写首句碎片，如 `第1章：好的`、`8. 都是一千曝光 对 你先想 加起来十万曝光…`。

---

## 4. 文件结构核对（以后按这份路径取文件）

### 4.1 实际文件清单（安装目录 `D:\Users\Administrator\AppData\Local\BiliNote\`）

```
data\
  session.lock                 120 B   当前进程会话标记 {pid, started_at, graceful}
  safe_mode.json               173 B   GPU 安全模式状态 {active:false, reason:"用户手动重新启用 GPU"}

note_results\
  56e742db-d5fd-4871-af39-e50ac6100b25.json            573 KB  最终结果 {markdown, transcript, audio_meta}
  56e742db-..._audio.json                               39 KB  音频元信息（含 raw_info、封面、时长）
  56e742db-..._transcript.json                         461 KB  转写原文（segments + raw.duration）
  56e742db-..._markdown.md                              36 KB  成稿（= artifacts/note.md，不含来源链接行）
  56e742db-...status.json                               11 KB  状态与事件流（events 数组，44 条）
  85d5605f-...（同上 5 个文件，同一视频 p=1 重跑，_markdown.md 39984 B）
  6b7d35a2-...（同上 5 个文件，小宇宙）
  f6e7511b-...（同上 5 个文件，**没有 artifacts 目录**）
  artifacts\
    56e742db-...\{manifest,outline,threads,composition,qa}.json + cards\chapter_01..10.json + transcript.json + note.md + bodies\.signature
    85d5605f-...\{...同上，cards\chapter_09.json 为失败卡}
    6b7d35a2-...\{...同上，cards\chapter_08.json 为失败卡}
```

### 4.2 命名规则

| 类别 | 规则 | 说明 |
| --- | --- | --- |
| 最终结果 | `note_results/{task_id}.json` | `task_id` 为 UUID；内容只有 markdown/transcript/audio_meta |
| 音频元信息 | `note_results/{task_id}_audio.json` | `file_path` 指向 `data\{video_id}.mp3`，文件已删除 |
| 转写缓存 | `note_results/{task_id}_transcript.json` | **不在 `data/`**；是续跑/重试用到的缓存 |
| 成稿 Markdown | `note_results/{task_id}_markdown.md` | 与 `artifacts/{task_id}/note.md` 一致，比结果 json 少首行来源链接 |
| 状态与事件 | `note_results/{task_id}.status.json` | 前端进度面板数据源，含 `events[]`、`sub`、`code` |
| 流式草稿 | `note_results/{task_id}.stream.md` | 流式生成时写，成功后删除（`note.py:1096`、`1123`），本次上传中不存在属正常 |
| 长视频产物 | `note_results/artifacts/{task_id}/…` | 仅长视频任务有；`cards/chapter_{NN}.json` 两位序号 |
| 音频临时文件 | `data/{video_id}.mp3` / `data/{video_id}_p1.mp3` | 任务结束即删；带 `?p=1` 的 URL 会多出 `_p1` 后缀 |
| 截图 | `static/screenshots/screenshot_{NNN}_{uuid}.jpg` | **平铺命名，不是按 task 分目录** |
| Cookie 等配置 | `config/downloader.json`（相对工作目录） | `CookieConfigManager` 固定路径；本次缺失 |

### 4.3 与代码预期不一致的地方（要特别注意）

1. **`static/screenshots/{task_id}/` 这个目录并不存在，代码也不会创建。**
   - `note.py:58` 只有 `IMAGE_OUTPUT_DIR = os.getenv("OUT_DIR", "./static/screenshots")`；`note.py:1176-1180` 调 `generate_screenshot(...)`，文件名由 `backend/app/utils/video_helper.py:26` 生成：`f"screenshot_{index:03}_{uuid.uuid4()}.jpg"`，URL 为 `/static/screenshots/{filename}`（平铺，无 task 子目录）。
   - 本次 4 个任务成稿里图片链接数均为 0、`Content-[` 时间戳标记也未转成链接，说明这几个任务**没开截图**（`screenshot=False`），所以 `static/screenshots` 里没有它们的产物也属正常。**以后要取截图，请按 `screenshot_NNN_<uuid>.jpg` 去翻 `static\screenshots\`，不要按 `{task_id}` 目录找。**
2. **转写缓存放错地方是最容易踩的坑**：`data\` 里永远不会有 `*_transcript.json`；要看转写请去 `note_results\{task_id}_transcript.json`。
3. **`f6e7511b`（16 分钟）没有 `artifacts/` 目录**：短任务走单次总结，没有分章产物；长任务才生成 `artifacts/{task_id}/`。
4. **`artifacts/{task_id}/bodies/` 只有 `.signature`**，没有任何正文分片文件，说明“章节正文落盘”这一步没有产出（或已被清理），排查分章问题时要看 `cards/` 与 `note.md`，别指望 `bodies/`。
5. **同一视频产生了两套 task 目录**：`56e742db`（`BV1bqCkzFEWJ.mp3`）与 `85d5605f`（`BV1bqCkzFEWJ_p1.mp3`）转写 md5 完全相同（`6a7d926f270efca26893702275b6d770`），但成稿长度不同（结果 json 的 markdown 分别为 13785 / 15919 字）。**转写缓存按 task_id 隔离，不按 video_id 去重**，重跑一次就多存一份 460 KB 转写 + 一套 artifacts。
6. **`app.log` 没有 `note_results` 的绝对路径日志**，只有 `D:\Users\Administrator\AppData\Local\BiliNote\data\...`；推测工作目录即安装根目录（`D:\Users\Administrator\AppData\Local\BiliNote\note_results`）。若要 100% 确认，下次请一并提供 `note_results` 的父目录（安装根目录）清单。
7. **`data/` 里的 `session.lock` 显示 `graceful: false`**、`started_at 2026-12-21 15:42:22`，说明 12-21 那次启动后进程没有正常收尾（日志最后一条为 17:17:26，之后无 shutdown 记录）。与本次三个问题无直接关系，但会影响下次启动的“残留任务恢复”判断。

---

## 5. 给“字幕修复”任务的具体结论（可直接转交）

1. **不是“没请求”，是“游客态请求”**：6 次全部请求到 `api.bilibili.com/x/player/wbi/v2`，`code=0`，`data.subtitle.subtitles` 为空；`x/web-interface/view` 每次都正常返回 cid（`44434919379`、`44411783080`）。
2. **不是“解析丢了”**：代码在“列表非空但无 `subtitle_url`”时会打另一句日志（`bilibili_subtitle.py:153`），本次 0 次出现；说明没进入解析阶段。
3. **AI 字幕从未被请求**：全仓库无 `aisubtitle` 字样，AI 字幕只能经 `subtitle_url` 获取，列表空 ⇒ 未请求 CDN。
4. **Cookie 缺失是已证实的必要条件缺失**：两次启动告警 + 全程无 `已生成 B站 Netscape Cookie 文件` + 请求头逻辑在 Cookie 为空时不带 `Cookie` 字段（`bilibili_subtitle.py:45-46`）。
5. **待验证的第二嫌疑**：`_list_subtitles()` 未带 `aid`、未做 wbi 签名（`bilibili_subtitle.py:82`）。配好 Cookie 后若仍为空，应优先加签名再判断。
6. **修复任务请顺手补两处可观测性**（本次无法定性的根因就在这里）：
   - 记录 `x/player/wbi/v2` 的 `code`/`subtitles` 长度（脱敏后）；
   - `bilibili_downloader.py:206` 的 `quiet: True` 改为捕获 yt-dlp 告警并打日志，否则永远看不到 `Subtitles are only available when logged in`；
   - 同任务内两次字幕请求（`note.py:312` 与 `note.py:952`）应复用第一次结果，避免重复打接口。
7. **回归验收**：同一个 `BV1bqCkzFEWJ`，配置 SESSDATA 后重跑，日志应出现 `B站直拉字幕成功: BV1bqCkzFEWJ p=... lan=ai-zh 共 N 段`，且 `note_results/{task_id}_transcript.json` 的 `raw.source` 为 `bilibili_player_api`（而不是 Whisper 的 `raw` 结构）。

---

## 6. 附：证据索引与安全提醒

- 日志行号均指上传的 `app.log`（2570 行）：第 1、1003 行（Cookie 未配置）；1051–1053、1056–1059、1294–1296、1306–1309、2229–2231、2243–2245（6 次字幕失败）；1065–1067（音频清理）；2038、2055（小宇宙解析）；2146（ch8 卡失败）、2161（成稿兜底）、2312（ch9 卡失败）。
- 关键代码：`backend/app/downloaders/bilibili_subtitle.py`（38–47、79–91、146–159）、`backend/app/downloaders/bilibili_downloader.py`（37、199–207、221）、`backend/app/services/note.py`（56–58、288–290、309–345、951–966、1094–1123）、`backend/app/services/cookie_manager.py:7`。
- **安全提醒**：`app.log` 第 44 行明文记录了 DeepSeek API Key（`sk-7751…`，本文已脱敏）。这份日志不适合直接外发或提交仓库，建议尽快在供应商侧轮换该 Key，并让后端在写日志时对 `api_key` 做掩码（`backend/app/services/provider.py` 的“更新模型供应商”日志）。
- 本次核对的产物均来自用户上传的 `data+note_results.zip` 与 `app.log`，未在任何环境重跑任务（无外网视频平台与 LLM 凭证），因此第 1 节的“AI 字幕未请求”是**代码路径 + 日志**的静态结论，第 1.7 节的第二嫌疑需要在真实环境验证。
