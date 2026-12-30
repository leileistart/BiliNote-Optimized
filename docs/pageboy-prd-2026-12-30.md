# 书童 Pageboy · 开发需求文档（PRD）

| 项目 | 内容 |
|---|---|
| 文档编号 | PRD-PB-2026-12-30 |
| 基线版本 | 书童 Pageboy v1.0.6（Release `installer-v1.0.6-r2` / r4 资产） |
| 编写日期 | 2026-12-30 |
| 目标读者 | 前端 / 后端 / 扩展 / 测试工程师 |
| 范围 | 界面对齐修复、非运行中任务删除、Cookie JSON 智能导入、Agent/MCP 设置入口与注册指引、Cookie 同步增强与明文收敛、原文时间戳跳原片 |
| 验收基线 | 全部改动不得影响现有视频下载链路、笔记生成、字幕/转写、Windows 安装包冒烟门禁（CI 11c） |

---

## 0. 背景与结论速览

本轮来自真实用户反馈与代码核查，共 6 项需求。**核心判断**：

1. **Cookie 相关能力已有大半，不必重开发插件**：`BillNote_extension` 已声明 `cookies` 权限与 `host_permissions`，5 个平台都有「从浏览器同步」按钮，后端 `/api/update_downloader_cookie` 与本机回环守卫已通。缺的是白名单过滤、关键字段校验、全平台入口与桌面端引导。
2. **用户实际在用的第三方工具是 Cookie-Editor（导出 JSON）**：应优先提供「整段 JSON 粘进来 → 软件按域名自动认平台、挑字段、转格式」，不改后端下载链路。
3. **失败任务删不掉是前端漏给按钮**：后端 `DELETE /api/tasks/{task_id}` 已完整实现；但前端 `removeTask` 现在调用的是破坏性更大的旧接口 `POST /api/delete_task`（按 video_id+platform 删除，会连带删笔记库文档与向量索引），需一并纠正。
4. **Agent/MCP 接口后端 100% 就位，界面与注册 0% 就位**：不是 npm 包，是 Python stdio 服务；设置页无入口，本机 WorkBuddy `mcp.json` 也未注册。
5. **「功能特性」对齐是真实 CSS 缺陷**：设置页全局样式里的相邻兄弟选择器误伤了 grid 卡片。

---

## 1. 需求总览

| FR | 名称 | 优先级 | 改动量 | 主要模块 | 依赖 |
|---|---|---|---|---|---|
| FR-01 | 设置-关于页「功能特性」对齐修复 | **P0** | 极小（1 CSS + 1 TSX） | 前端 | 无 |
| FR-02 | 失败 / 已取消任务删除入口 | **P0** | 小（3 前端文件） | 前端 | 无 |
| FR-03 | Cookie JSON 智能导入（Cookie-Editor 导出） | **P1** | 中（新增 1 解析文件 + 1 页面改造 + 单测） | 前端 | 无 |
| FR-04 | Agent / MCP 设置页与 stdio 注册指引 | **P1** | 中（新增 1 设置页 + 路由/菜单） | 前端 | 无（注册行为在用户侧完成） |
| FR-05 | Cookie 明文回显收敛为元数据接口 | **P1（建议同批）** | 中（后端 1 接口 + 前端/插件 2 调用方） | 后端 + 前端 + 扩展 | 与 FR-03/FR-06 共用展示层 |
| FR-06 | 自有插件同步白名单与全平台入口 | **P2** | 小（5–6 文件） | 扩展 + 前端 | 复用 FR-03 白名单定义 |
| FR-07 | 原文时间戳可点击跳转到原视频对应进度 | **P1** | 小（新增 1 纯函数 + 改 1 处渲染，不动后端） | 前端 | 无 |

**发布建议**：P0 单独可发（纯 UI、零后端风险）；P1 同批发布（含 FR-07）；P2 视用户是否嫌「每站导出一次」麻烦再排期。

---

## 2. 需求详情

### FR-01 · 设置-关于页「功能特性」对齐修复（P0）

**用户故事**：作为用户，我在「设置 → 关于」看到「功能特性」九宫格卡片上下错位、与页面其它区块边界不齐，希望所有卡片横平竖直、与页面版心统一。

**现状与根因（代码已核实）**

| 位置 | 问题 |
|---|---|
| `BillNote_frontend/src/index.css:1745` | `.pb-set-main [data-slot="card"] + [data-slot="card"] { margin-top: 20px; }` 本意是给**纵向堆叠**的卡片加间距，但相邻兄弟选择器在 `grid` 里同样命中：一行 3 张卡片中，第 1 张无 `margin-top`、第 2/3 张有 `20px`，导致首行卡片顶部错位、整块行距被额外抬高 |
| `BillNote_frontend/src/pages/SettingPage/about.tsx:23` | 外层 `<div className="container mx-auto px-4 py-12">` 与 `.pb-set-main .container`（`index.css:1722`，`max-width:860px; padding:34px var(--pb-pad-content) 40px`）混用 Tailwind 工具类；同页「快速开始」`max-w-3xl`（768px）、「归属声明」`max-w-3xl` 与「项目简介 / 功能特性」全宽（860px）三种宽度并存，造成视觉边界不齐 |
| `index.css:1738` | `.pb-set-main h2 + p` 覆盖项目简介段落的 `.pb-ui` 字号/颜色（14px 主色 → 13px 次级色），与卡片内文字层级不协调 |

**功能要求**

1. 将「纵向相邻卡片间距」限定为直接堆叠场景，不命中 grid 子项。推荐改法（二选一，工程师按实际 DOM 决定）：
   - `.pb-set-main [data-slot="card"] + [data-slot="card"]:not(.grid > *)`（若浏览器支持有限，改为在 about.tsx 的 grid 容器上加显式类如 `.pb-feature-grid`，CSS 用 `.pb-set-main .pb-feature-grid [data-slot="card"] { margin-top: 0; height: 100%; }`）；
   - 或把堆叠间距规则改为 `:where(.pb-set-main) > .container > [data-slot="card"] + [data-slot="card"]`，仅命中容器直接子级卡片。
2. 统一 About 页各 section 的版心宽度：全部使用 `.pb-set-main .container` 给定的 860px 版心，移除 `mx-auto max-w-3xl` 与 Tailwind `px-4 py-12` 的混用；需窄版的区块用统一 `max-w-3xl` 且明确左对齐或居中规则。
3. `Card` 保持 `h-full`，`CardContent` 保证每张卡片内标题与描述的上边距、行高一致；同一行卡片等高、顶端对齐，`gap` 只由 grid 的 `gap-6` 控制。
4. 「项目简介」段落显式保留 `.pb-ui`（14px/22px）样式，避免被 `h2 + p` 降为次级文字；若修改 `h2 + p` 需回归其它设置子页。

**验收标准**

- Given 打开 `/settings/about`，When 视口宽度 ≥ 1024px（3 列），Then 9 张功能卡片三列等宽、同行顶端与底端齐平、卡片间距上下左右均为 24px、无第 2/3 列额外 20px 偏移。
- Given 视口宽度 768–1023px（2 列）或 < 768px（1 列），Then 同行卡片同样顶端齐平，无错位。
- 「项目简介」「功能特性」「截图预览」「快速开始」「归属声明」左边界与版心一致；日读 / 夜读模式均正常。

**改动文件**：`BillNote_frontend/src/index.css`、`BillNote_frontend/src/pages/SettingPage/about.tsx`

**回归范围**：其它 `.pb-set-main` 设置子页（模型供应商、下载配置、音频转写、手机投递等）纵向堆叠卡片间距仍为 20px。

---

### FR-02 · 失败 / 已取消任务删除入口（P0）

**用户故事**：作为用户，任务失败后状态条一直挂着一条「没成功」的记录删不掉，我希望随手删掉失败记录，状态条也随之消失。

**现状与根因（代码已核实）**

| 层 | 现状 |
|---|---|
| 后端新接口 | `backend/app/routers/tasks.py:237` `DELETE /api/tasks/{task_id}` 完整可用：拒绝 `ACTIVE_STATUSES` 或持有执行租约的任务（409），PENDING 先取消，先 `cleanup_task(task_id)` 再 `task_dao.delete_task(task_id)`，按单个 task_id 精确删除，不碰已生成笔记 |
| 后端旧接口 | `backend/app/routers/note.py:446` `POST /api/delete_task` 按 `video_id + platform` 删除，会连带删除所有关联任务、笔记库文档、向量索引与文件 |
| 前端 store | `BillNote_frontend/src/store/taskStore/index.ts:401` `removeTask` 已封装，但第 412 行调的是旧接口 `delete_task({ video_id, platform })` —— **存在误删同视频其它记录和已生成笔记的风险** |
| 前端界面 | `Inbox.tsx:176` 失败行 `.fail-ops` 只有「重试 / 详情」；`Queue.tsx:121` 卡片 `.q-acts` 只有「详情 / 取消 / 重试 / 打开笔记」，**均无删除按钮** |

**功能要求**

1. 在 `Inbox.tsx` 的 `FailRow` 操作区增加「删除」按钮（`pb-btn pb-btn-quiet pb-btn-sm`），与「重试 / 详情」同排。
2. 在 `Queue.tsx` 的 `TaskCard` 操作区增加「删除」按钮：**所有非运行中任务**（`queued` / `success` / `failed` / `canceled`）均可删除；`running` 执行中任务不展示删除（与后端 409 语义一致）。用户已拍板「所有非运行中的任务都能删除」；删除只影响该条任务记录与临时文件，不删除笔记库文档。
3. 删除前二次确认（轻量确认弹窗或 `window.confirm` 统一纸墨风格），文案明确「仅删除这条任务记录与临时文件，不会删除笔记库里已生成的笔记」。
4. 将 `taskStore.removeTask` 改为调用 `DELETE /api/tasks/{task_id}`（新增 `src/services/task.ts` 方法或复用现有 request），成功后从本地 `tasks` 移除并同步 `workspaceStore`；后端返回 409 时 toast 提示「任务正在执行，请等待结束或先取消后再删除」。
5. 删除当前失败列表中最后一条失败任务后，贴边状态条的失败提示与「X 条没成功」计数自动消失（依赖现有派生状态，无需额外硬编码）。

**验收标准**

- Given 存在一条 FAILED 任务，When 在首页状态条展开失败行点「删除」并确认，Then 该行消失、失败计数减 1、计数归零时状态条失败提示消失；后端 `DELETE /api/tasks/{task_id}` 返回 200，数据库中该 task_id 不存在。
- Given 同一 `video_id + platform` 下有一条 FAILED 任务和一条 SUCCESS 任务及已生成笔记，When 删除 FAILED 任务，Then SUCCESS 任务与笔记库文档均不受影响（回归 FR-02 修复的核心风险）。
- Given 任务处于执行中，When 尝试删除（含并发竞态），Then 前端提示 409 文案，任务不被误删、前端状态与后端保持一致。
- 取消 / 重试 / 打开笔记等既有按钮行为不变。

**改动文件**：`BillNote_frontend/src/pages/Workbench/Inbox.tsx`、`BillNote_frontend/src/pages/Workbench/Queue.tsx`、`BillNote_frontend/src/store/taskStore/index.ts`、`BillNote_frontend/src/services/task.ts`（或对应 API 服务文件）

**测试要点**：后端已有 `backend/tests/test_task_api.py:145 test_delete_task_endpoint`，无需改后端；补前端删除成功 / 409 / 二次确认取消三条交互用例。

---

### FR-03 · Cookie JSON 智能导入（P1）

**用户故事**：作为已经在用 Cookie-Editor 的用户，我把导出的整段 JSON 粘进书童（或拖入 `.json` 文件），软件自己认出是哪个平台、挑出必要字段并保存，我不用再按 F12、找字段、拼字符串。

**现状与根因**：桌面端 `BillNote_frontend/src/components/Form/DownloaderForm/Form.tsx` 只有一个纯文本 Textarea，要求用户手工拼接 `name=value; name=value`；5 个平台各重复一次，且无字段校验。后端 `POST /api/update_downloader_cookie` 已接收 `platform` + `cookie` 字符串，下载器按 `split("; ")` 读取，无需改动。

**功能要求**

1. 新增纯前端解析模块 `BillNote_frontend/src/lib/cookieImport.ts`（含纯函数，便于单测）：
   - **输入**：Cookie-Editor「Export → JSON」导出的数组（每项含 `name`、`value`、`domain`，可选 `path` / `secure` / `httpOnly`）；兼容单个对象、以及对象包裹 `{ cookies: [...] }` 的常见变体；非法 JSON 给出明确中文错误。
   - **平台识别**：按 `domain` 后缀匹配（域名去掉前导点后，等于目标域或以 `.目标域` 结尾）：
     | 平台 | 主域 | 白名单字段（`required` 标必填） |
     |---|---|---|
     | `bilibili` | `bilibili.com` | `SESSDATA`（必填）、`bili_jct`、`DedeUserID` |
     | `youtube` | `youtube.com` | `SID`、`HSID`、`SSID`、`APISID`、`SAPISID` |
     | `douyin` | `douyin.com` | `sessionid`、`ttwid`、`msToken` |
     | `kuaishou` | `kuaishou.com` | `did`、`kuaishou.server.web_st`、`userId` |
     | `xiaohongshu` | `xiaohongshu.com` | `web_session`（必填）、`a1` |
   - 白名单字段与 `Form.tsx` 的 `COOKIE_GUIDES` 及 `BillNote_extension/src/logic/cookies.ts` 保持一致，建议抽成共享常量 `cookieWhitelist.ts` 供 FR-06 复用。
   - **过滤与转换**：只保留白名单字段；对 `value` 做 URL 解码（Cookie-Editor 导出可能已编码）与首尾空白处理；跳过空值；输出 `name=value; name=value` 格式。
   - **自动分发**：一段 JSON 可包含多平台 Cookie，按域名分别归到对应平台；不认识的域名（统计、广告、Google 其他服务等）直接跳过并计入「跳过 N 条无关域名」。
   - **结果预览**：返回 `{ byPlatform: Record<Platform, { pairs, missingRequired }>, skippedCount, totalCount }`，界面先展示「识别到 B站 3 条、小红书 2 条、跳过 18 条无关域名」，缺必填字段时标黄提示「缺 SESSDATA，请先在浏览器登录 bilibili.com 后重新导出」。
2. 改造 `Form.tsx`：
   - 教程默认折叠优先级调整为「JSON 智能导入 → 插件同步 → 手抄兜底」；
   - 增加「粘贴 Cookie-Editor JSON」模式切换（或在同一输入框自动识别：首字符为 `[` 或 `{` 时启用 JSON 解析），并支持拖拽 `.json` 文件；
   - 提供「识别并导入」按钮：显示预览 → 用户点确认后调用现有 `updateDownloaderCookie({ platform, cookie })` 逐平台保存；
   - 保留原手工输入与「保存 / 清空输入 / 删除已保存的 Cookie」按钮，不破坏现有流程；
   - 文案讲人话：「打开 Cookie-Editor → 在当前站点点 Export（JSON）→ 复制整段粘到这儿」，并附「一键清空已保存凭证」入口。
3. 后端 `POST /api/update_downloader_cookie` 与 `backend/app/services/cookie_manager.py` **不改**（如 FR-05 同期落地，则前端改调元数据接口，见第 3 节）。

**验收标准**

- Given 粘贴一份含 bilibili.com / 无关统计域的 Cookie-Editor JSON，When 点「识别并导入」并确认，Then 仅 bilibili 的 `SESSDATA` / `bili_jct` / `DedeUserID` 被写入 `config/downloader.json` 中 `bilibili.cookie`，无关域名不落盘。
- Given 一份 JSON 同时含 5 个平台 Cookie，When 导入，Then 5 个平台分别写入各自字段，预览显示各平台命中条数与跳过条数。
- Given 某平台缺少必填字段（如 bilibili 无 `SESSDATA`），When 预览，Then 明确提示缺失项，用户仍可选择仅导入其它平台或取消。
- Given 粘贴非 JSON 的旧式 `name=value; name=value` 文本，Then 走原手工保存逻辑，不报错。
- 导入后下载器实际请求携带正确 Cookie（用一条需登录的视频链接回归，不改动下载代码）。

**改动文件**：新增 `BillNote_frontend/src/lib/cookieImport.ts`（+ `cookieImport.spec.ts`）、新增共享白名单常量、修改 `BillNote_frontend/src/components/Form/DownloaderForm/Form.tsx`、修改 `BillNote_frontend/src/pages/Onboarding/index.tsx` 第 3 步文案。

**安全约束**：JSON 仅在浏览器本地解析，不上传第三方；解析结果与 Cookie 不写入控制台日志、不写入错误上报；落盘仍为后端本机 `config/downloader.json`。

---

### FR-04 · Agent / MCP 设置页与 stdio 注册指引（P1）

**用户故事**：作为想把书童接进 Claude / WorkBuddy 等 Agent 的用户，我希望在设置里看到「Agent / MCP 接入」，能一键复制配置片段、知道要填什么、怎么验证连通。

**现状与根因（代码已核实）**

- 后端已完整提供 5 个 HTTP 接口（`backend/app/routers/agent.py`：`/api/agent/tasks`、`/api/agent/tasks/{task_id}`、`/api/agent/tasks/{task_id}/note`、`/api/agent/tasks`、`/api/agent/tasks/{task_id}/cancel`；本机回环免令牌，外部调用用「手机投递」令牌）。
- MCP stdio 服务已完整实现：`backend/integrations/mcp_server.py`（协议 `2024-11-05`，工具 `submit_video / get_task_status / get_note / list_tasks / cancel_task`，`submit_video` 必须立即返回 `task_id`）；CLI `backend/cli/pageboy.py`；独立依赖 `backend/requirements-agent.txt`（仅 `httpx>=0.27,<0.29`）。
- 测试已齐：`backend/tests/test_agent_api.py`、`test_agent_cli.py`、`test_mcp_tools.py`。
- **缺口**：`BillNote_frontend/src/pages/SettingPage/Menu.tsx` 与 `App.tsx` 路由均无入口；README 无说明；本机 `C:\Users\Administrator\.workbuddy\mcp.json` 的 `mcpServers` 为空。

**功能要求**

1. 新增设置子页 `BillNote_frontend/src/pages/SettingPage/Agent.tsx`，在 `Menu.tsx`「应用」分组增加 `{ label: 'Agent / MCP 接入', to: '/settings/agent' }`，在 `App.tsx` 增加 lazy import 与路由 `path="agent"`。
2. 页面内容（遵循 `.pb-set-main` 纸墨版式）：
   - 一句话说明：「让 Claude / WorkBuddy 等 AI 助手直接把 video 链接交给书童生成笔记」；
   - **前置条件清单**：后端已启动（默认 `http://127.0.0.1:8483`）；本机有 Python 3.10+ 且装了 `pip install -r backend/requirements-agent.txt`；**明确标注该能力目前仅源码部署可用，Windows 安装包未内置 MCP 脚本**（见「风险与边界」）；
   - **配置片段**（按客户端类型给出 JSON，带「一键复制」按钮）：
     ```json
     {
       "mcpServers": {
         "pageboy": {
           "command": "python",
           "args": ["<书童仓库绝对路径>/backend/integrations/mcp_server.py"],
           "env": {
             "PAGEBOY_SERVER": "http://127.0.0.1:8483"
           }
         }
       }
     }
     ```
     非本机访问时补 `PAGEBOY_TOKEN`（从「手机投递」页获取令牌）；兼容旧环境变量 `BILINOTE_SERVER` / `BILINOTE_TOKEN` 但新配置统一用 `PAGEBOY_*`；
   - **可用工具表**：5 个工具名称、用途、关键参数，并说明典型调用链 `submit_video → 轮询 get_task_status（约 3 秒）→ get_note`；
   - **连通性自检按钮**：调用 `GET /api/sys_health`（或 `/api/agent/tasks?limit=1`）验证后端在线，展示「后端已连接 / 连不上后端」；MCP 进程本身由 Agent 客户端拉起，前端不直接启动 stdio 进程；
   - **令牌安全提示**：不要把 `PAGEBOY_TOKEN` 贴进公开分享的配置或提交进 Git。
3. 在 `README.md` 增加「Agent / MCP 接入」小节（含同一配置片段与 CLI 用法）。

**验收标准**

- Given 打开 `/settings/agent`，When 点击「一键复制」，Then 剪贴板得到合法 JSON，把 `<书童仓库绝对路径>` 替换为真实路径后可直接粘贴进 Agent 客户端配置。
- Given 后端在线，When 点「连通性自检」，Then 显示已连接；后端离线时给出明确排查提示。
- Given 在 WorkBuddy 的 `mcp.json` 中按配置片段注册并重启客户端，Then `tools/list` 能看到 5 个工具；对话中说「把这条链接做成笔记」，`submit_video` 立即返回 `task_id`，轮询后 `get_note` 返回 Markdown 笔记。
- 设置菜单其它分组与路由不受影响。

**改动文件**：新增 `BillNote_frontend/src/pages/SettingPage/Agent.tsx`、修改 `BillNote_frontend/src/pages/SettingPage/Menu.tsx`、`BillNote_frontend/src/App.tsx`、`README.md`。

---

### FR-05 · Cookie 明文回显收敛为元数据（P1，建议同批）

**用户故事**：作为用户，我不希望打开设置页就把完整登录凭证明文摊在屏幕上，我只想知道「配没配、字段齐不齐、什么时候更新的」。

**现状与根因**：`backend/app/routers/config.py:29` `GET /api/get_downloader_cookie/{platform}` 返回完整 `cookie` 字符串；`Form.tsx:85` 与 `BillNote_extension/src/options/pages/Downloader.vue:25` 都依赖该明文回显并放进 Textarea。Cookie 等同账号密码，明文回显放大泄露面。

**功能要求（推荐的兼容性方案）**

1. 新增元数据接口 `GET /api/downloader_cookie_meta/{platform}`（或为现有接口加 `?meta_only=1` 参数），返回：
   ```json
   {
     "platform": "bilibili",
     "configured": true,
     "entry_count": 3,
     "required_fields": ["SESSDATA"],
     "missing_required": [],
     "updated_at": "2026-12-30T10:00:00"
   }
   ```
   **不返回任何 Cookie 值**。
2. `POST /api/update_downloader_cookie` 写入时同步记录 `updated_at`（`CookieConfigManager.set` 扩展结构，保持向后兼容读取旧 `{"cookie": "..."}` 格式）；提供 `DELETE /api/downloader_cookie/{platform}` 或保留现有传空串清除语义。
3. 桌面端 `Form.tsx` 与插件 `Downloader.vue` 改为默认展示元数据与「已配置 / 缺字段 / 更新时间」，Textarea 仅作**手动输入新值**用，不再回填旧明文；提供「清除该平台 Cookie」按钮。
4. 过渡期保留旧 `GET /api/get_downloader_cookie/{platform}`（标记 deprecated，仅本机回环可用，受 `LanGuardMiddleware` 约束），待插件与桌面端全部迁移后再移除。

**验收标准**

- Given 已配置 bilibili Cookie，When 打开设置页或插件下载配置页，Then 页面不出现任何 `SESSDATA=...` 明文，仅显示「已配置 / 3 项 / 关键字段齐全 / 更新时间」。
- Given 手工输入或 JSON 导入 / 插件同步写入 Cookie，Then 元数据立即反映最新条数与更新时间。
- Given 传空串清除，Then 元数据变为「未配置」。
- 旧版插件若仍调用旧接口，行为不中断。

**改动文件**：`backend/app/routers/config.py`、`backend/app/services/cookie_manager.py`、`BillNote_frontend/src/services/downloader.ts`、`BillNote_frontend/src/components/Form/DownloaderForm/Form.tsx`、`BillNote_extension/src/logic/api.ts`、`BillNote_extension/src/options/pages/Downloader.vue`。

---

### FR-06 · 自有插件同步白名单与全平台入口（P2）

**用户故事**：作为装了 Pageboy 插件的用户，我希望在插件设置页点一次「全部同步」就把 5 个平台登录态刷新完，且只传输必要字段。

**现状**：`BillNote_extension/src/manifest.ts` 已声明 `cookies` 权限与 `host_permissions: ['*://*/*']`；`Downloader.vue` 已有 5 平台「从浏览器同步」按钮；但 `BillNote_extension/src/logic/cookies.ts:25` 的 `readBrowserCookies` 用 `browser.cookies.getAll({ domain })` **整域全量读取**，风险提示仅覆盖小红书，`Form.tsx` 仅小红书开放同步入口，`Onboarding` 第 3 步仍写「桌面版需手动复制」。

**功能要求**

1. `cookies.ts` 增加白名单过滤与关键字段校验，复用 FR-03 的 `cookieWhitelist` 常量或等价定义；`syncCookieToBackend` 返回 `{ ok, count, missingRequired, error }`，缺必填字段时提示「当前浏览器没有 bilibili.com 的 SESSDATA，请先在浏览器登录」。
2. `Downloader.vue`：风险提示扩到全 5 平台，新增「全部同步」按钮（顺序执行、逐平台反馈成功/失败，不覆盖已配置但当前浏览器未登录的平台）；默认仅用户主动点击触发，不做自动同步。
3. `Form.tsx`：`COOKIE_GUIDES` 全平台设 `extensionSync: true`，同步引导文案按当前平台动态生成；保留「已完成同步，刷新」按钮。
4. `Onboarding` 第 3 步改为「同步优先，手抄与 JSON 导入兜底」。

**验收标准**

- Given 浏览器登录了 B 站但未登录 YouTube，When 点「全部同步」，Then bilibili 写入白名单字段并显示「已同步 3 条」，youtube 提示「未找到登录态，已保留原配置」，不覆盖为空。
- 插件同步请求体中不含白名单以外的 Cookie 字段（抓包或单测 `cookies.spec.ts` 验证）。
- 权限审核说明补齐：`manifest.ts` 用途描述明确「仅用户主动点击时按白名单读取目标站 Cookie 并写入本机书童后端」。

**改动文件**：`BillNote_extension/src/logic/cookies.ts`、`BillNote_extension/src/tests/cookies.spec.ts`、`BillNote_extension/src/options/pages/Downloader.vue`、`BillNote_frontend/src/components/Form/DownloaderForm/Form.tsx`、`BillNote_frontend/src/pages/Onboarding/index.tsx`。

---

### FR-07 · 原文时间戳可点击跳转到原视频对应进度（P1）

**用户故事**：作为读者，我在「原文」里看到 `Content:[00:00]`、`Content:[01:01]` 这样的时间码时，希望点一下就能在浏览器打开原视频并自动跳到那一秒，而不是只能自己手动拖进度条。

**现状与根因（代码已核实）——功能已有 80%，只漏了原文链路**

| 层 | 现状 |
|---|---|
| 后端笔记生成 | `backend/app/utils/note_helper.py:34` `replace_content_markers()` 已把 `*Content-[mm:ss]*` 转成 `[原片 @ mm:ss](https://www.bilibili.com/video/...&t=秒数)` / YouTube `?v=...&t=N s`；`backend/app/services/note.py:2235` 仅在用户勾选「原片跳转」(`link`) 时作用于**笔记 markdown** |
| 前端渲染 | `BillNote_frontend/src/components/note/reading/markdown.tsx:175` 已把 `[原片 @ mm:ss](url)` 渲染成带播放图标的可点击 chip（`.note-time-chip`），点击 `target="_blank"` 打开系统浏览器并定位到该秒数 |
| 原文链路（缺口 1） | 原文 `verbatimContent` 由 `backend/app/services/verbatim/generator.py:534` 生成 `*Content-[mm:ss]*`，**从未经过 `replace_content_markers`**；`ReadingPage.tsx:233` 只做 `prepareNoteMarkdown`，裸时间戳在「原文 / 对照」里始终是纯文本 |
| 原文链路（缺口 2） | 截图中的 `Content:[00:00]` 是 `*Content:[00:00]*`（冒号在 `Content` 后、方括号包时间），与后端正则支持的 `Content-[mm:ss]` / `Content-mm:ss` 均不匹配；这类历史笔记即使走笔记链路也不会转链接 |
| 现成数据 | `WorkspaceDocument`（`types/workspace.ts:88,98`）已带 `platform` 与 `videoUrl`，后端 `document_dao._doc_to_dict` 已返回 `source_url` / `platform` / `video_id`，**前端渲染时无需新增接口** |

**功能要求（推荐最小方案：纯前端渲染时转换）**

1. 新增纯函数模块 `BillNote_frontend/src/lib/originTimestamp.ts`（+ `originTimestamp.spec.ts`）：
   - 输入：`markdown`、`videoUrl`、`platform`；
   - 统一正则兼容 `*Content:[mm:ss]*`、`*Content-[mm:ss]*`、`Content:[mm:ss]`、`Content-[mm:ss]`、`*Content-mm:ss*`，支持 `mm:ss` 与 `h:mm:ss`；只替换独立时间标记，不误伤正文里的时间区间叙述；
   - 输出 `[原片 @ mm:ss](<跳转 URL>)`，交给现有 `markdown.tsx` 的 `note-time-chip` 渲染，无需新组件；
   - URL 构造按平台：
     - `bilibili`：基于 `videoUrl`（或 `video_id` 的 `BVxxx[_pN]` 形式）构造，无 `?` 时用 `?t={秒}`、已有 `?` 时用 `&t={秒}`，分 P 保留 `?p=N`；顺带规避后端 `note_helper.py:67` 单 P 场景拼出 `.../BVxxx&t=61`（缺 `?`）的既有缺陷；
     - `youtube`：`?t={秒}s`（或 `&t={秒}s`）；
     - `douyin` / `kuaishou`：平台无稳定秒级定位参数时回退为原视频链接（可点开，但需手动定位），界面/tooltip 如实说明；
     - `xiaohongshu` / `xiaoyuzhou` / `local`：无稳定跳转，保留纯文本时间戳，不生成伪链接。
2. 在 `ReadingPage.tsx:233` 的 `srcMarkdown` 计算中套用该函数（传入 `doc.videoUrl`、`doc.platform`），使「原文」与「对照」两处自动生效；**笔记 Tab 已有链接不重复处理**（可加保护：已包在 `[原片 @ ...](...)` 中的不二次替换）。
3. 历史笔记立刻生效：因为转换发生在渲染期，不需要数据迁移或重生成。
4. 点击跳转统一走 `services/desktop.ts` 的 `openExternalUrl`：优先系统默认浏览器，未设置默认浏览器时依次回退 Edge / Chrome（Windows 必带），非 Tauri 环境回退 `window.open`；用户已确认「打开系统浏览器定位」为预期。

**验收标准**

- Given 打开任一历史笔记的「原文」Tab，When 看到 `Content:[00:00]` 或 `*Content-[01:01]*`，Then 显示为带播放图标的可点击 chip，点击后在系统浏览器打开原视频并跳到对应秒数（B站/YouTube 精确秒级）。
- Given 切换到「对照」Tab，Then 原文栏时间戳同样可点击；左侧笔记栏原有的 `原片 @ mm:ss` 不受影响、不出现双重链接。
- Given 平台为小红书 / 小宇宙 / 本地视频，Then 时间戳保持纯文本，不生成会 404 的伪链接。
- Given `Content:[01:02:30]` 超过 1 小时，Then 正确换算为 3750 秒，显示标签保持 `01:02:30`。
- 复制原文 / 导出原文 `.md` 仍为原始书面稿文本，不被注入 Markdown 链接。

**不做（本期边界）**：桌面端内嵌播放器跳转（各平台 iframe 嵌入限制多，改动大）；修改后端原文落库内容或做历史数据迁移。若后续希望导出的原文 `.md` 也带链接，再单独扩展 `replace_content_markers` 并做迁移。

**改动文件**：新增 `BillNote_frontend/src/lib/originTimestamp.ts`（+ 单测）、修改 `BillNote_frontend/src/pages/Reading/ReadingPage.tsx`（1 处 `useMemo`）。

---

## 3. 接口契约速查

| 接口 | 方法 | 用途 | 状态 |
|---|---|---|---|
| `/api/update_downloader_cookie` | POST | `{ platform, cookie }` 写入本机 `config/downloader.json` | 已有，复用 |
| `/api/get_downloader_cookie/{platform}` | GET | 返回明文 Cookie | 已有，FR-05 标 deprecated |
| `/api/downloader_cookie_meta/{platform}` | GET | 仅返回配置元数据 | **FR-05 新增** |
| `/api/tasks/{task_id}` | DELETE | 按单个 task_id 精确删除任务及临时文件，409 拒绝运行中 | 已有，FR-02 改接 |
| `/api/delete_task` | POST | 旧接口，按 video_id+platform 删除并连带删笔记/索引 | 已有，FR-02 不再调用 |
| `/api/agent/tasks` | POST / GET | 提交视频 / 列出任务 | 已有 |
| `/api/agent/tasks/{task_id}` | GET | 查询任务状态 | 已有 |
| `/api/agent/tasks/{task_id}/note` | GET | 取 Markdown 笔记与书面原文 | 已有 |
| `/api/agent/tasks/{task_id}/cancel` | POST | 取消排队任务 | 已有 |
| `/api/sys_health` | GET | 后端健康检查 | 已有 |

**安全边界**：`backend/app/utils/lan_guard.py` 已限制非回环访问；Cookie 写入与元数据读取链路仅走本机回环，不进日志、不进错误上报。

---

## 4. 关于「在 Agent 客户端注册一次 stdio 服务」

**给工程师的准确定义**：MCP（Model Context Protocol）是 Agent 客户端调用外部工具的标准协议。**stdio 传输**指客户端把 `backend/integrations/mcp_server.py` 作为子进程启动，通过标准输入/输出逐行交换 JSON-RPC 2.0 消息——不开监听端口、不常驻后台、无需额外部署服务。

**「注册一次」**即在 Agent 客户端的配置文件（如 WorkBuddy 的 `~/.workbuddy/mcp.json`、Claude Desktop 的 `claude_desktop_config.json`）中写入上面 FR-04 的 `mcpServers.pageboy` 条目并重启客户端。之后客户端自动拉起该进程，`tools/list` 发现 5 个工具，用户在对话里即可让 Agent 调用书童生成笔记。

**当前边界（必须如实告知用户）**：该脚本位于**源码仓库**中，Windows 安装包（PyInstaller sidecar + Tauri）并未打包 `integrations/mcp_server.py` 与 `backend/cli/client.py`。因此安装包用户若要使用 MCP，需要：源码环境 + Python 3.10+ + `pip install -r backend/requirements-agent.txt`。若后续要让安装包用户也能用，需另立需求：把 MCP 脚本与 CLI 随 sidecar 一起打包，并在设置页提供自动检测与一键生成配置（本期不在范围内）。

---

## 5. 验收与测试清单

| 编号 | 验证项 | 方式 |
|---|---|---|
| T-01 | About 页 3 列 / 2 列 / 1 列卡片对齐，日读 / 夜读 | 手工 + 截图对比 |
| T-02 | 设置子页纵向卡片仍保持 20px 间距 | 回归 3 个设置子页 |
| T-03 | 失败任务删除后状态条计数与失败提示消失 | 手工 + 前端交互单测 |
| T-04 | 删除 FAILED 任务不影响同视频 SUCCESS 任务与笔记库文档 | 手工 + 后端回归 |
| T-05 | 执行中任务删除返回 409 且前端给出中文提示 | 手工 |
| T-06 | Cookie-Editor JSON 解析：多平台分发、白名单过滤、无关域名跳过、缺必填提示、非法 JSON、旧式文本兼容 | `cookieImport.spec.ts` 单测 |
| T-07 | 导入后实际下载需登录视频成功 | 端到端手工 |
| T-08 | 设置页无 Cookie 明文回显；元数据准确 | 手工 + 接口单测 |
| T-09 | `/settings/agent` 配置片段合法、一键复制、连通性自检 | 手工 |
| T-10 | WorkBuddy / Claude 注册 stdio 后 `tools/list` 与完整调用链通过 | 客户端实测 + 已有 `test_mcp_tools.py` |
| T-11 | 插件全平台同步、白名单过滤、未登录平台不覆盖 | `cookies.spec.ts` + 手工 |
| T-12 | 安装包 CI 11c 冒烟门禁通过（`/api/sys_health`） | GitHub Actions |
| T-13 | 原文 `Content:[mm:ss]` / `Content-[mm:ss]` / `h:mm:ss` 渲染为可点击 chip，点击跳到对应秒数；对照模式不双重转换；小红书/小宇宙保持纯文本 | `originTimestamp.spec.ts` + 手工 |

---

## 6. 风险、边界与非目标

| 风险 / 边界 | 等级 | 应对 |
|---|---|---|
| Cookie 等同账号凭证，明文落盘 `config/downloader.json` | 高 | FR-05 消除页面回显；后续可迁系统凭据环；始终只走本机回环、不进日志 |
| 第三方 Cookie 导出扩展接触全站 Cookie | 中 | 只推荐用户临时使用；导入端白名单过滤，不存储原始 JSON |
| 平台改 Cookie 字段名 / 域名导致同步或导入失效 | 中 | 关键字段校验 + 明确缺失提示；白名单集中定义便于一处更新 |
| 用户主力浏览器与装插件的浏览器不同 | 中 | 引导文案明确「装在你登录目标站的那个浏览器里」 |
| 安装包不含 MCP 脚本 | 中 | 设置页如实标注仅源码部署可用；安装包内置列为后续需求 |
| `removeTask` 改接新接口后，旧缓存中的任务缺少 `task_id` | 低 | 删除前从 `workspaceStore` 按 task 对象取真实 `id`，缺失时回退刷新服务端列表后再删 |
| 浏览器安全边界：桌面网页无法直接调用 `browser.cookies` | — | 「一键同步」的准确语义是「在插件设置页点一次全部同步」，非桌面端直读 |

**非目标（本期不做）**：桌面端内嵌浏览器登录、跨设备 Cookie 云同步、系统凭据环加密迁移、MCP 服务随安装包内置、运行中任务强制中止。

---

## 7. 实施顺序

1. **批次 1（P0，可独立发版）**：FR-01 + FR-02 —— 纯前端，零后端风险，快速消除用户可见痛点；跑 T-01~T-05。
2. **批次 2（P1）**：FR-03 + FR-04 + FR-05 + FR-07 —— 先抽共享白名单与 `cookieImport.ts`，再做设置页与元数据接口；三处调用方（桌面端 Form、插件 Downloader、后端 config）同批改完，避免明文接口长期残留；FR-07 为纯前端增量、可与本批任意时点合入；跑 T-06~T-10、T-12、T-13。
3. **批次 3（P2，按需）**：FR-06 —— 复用批次 2 白名单，插件侧加「全部同步」与全平台入口；跑 T-11。

**交付前统一检查**：`tsc --noEmit`、`npx vite build --emptyOutDir false`、后端 `pytest`、`BillNote_extension` 单测；如有安装包改动，必须通过 CI 11c 冒烟门禁，禁止出现「一次安装一次报错」回归。

### 落地记录（2026-12-30）

全部 FR-01 ~ FR-07 已按「P0 → P1 → P2」顺序落地，未改动打包脚本、依赖清单、CI 配置与数据库结构，安装包链路零新增风险。验证结果：

| 验证项 | 结果 |
|---|---|
| 前端 `tsc --noEmit` | 通过 |
| 前端 `vitest run` | 4 文件 / 36 用例通过（含 `cookieImport`、`originTimestamp` 新增单测） |
| 前端 `npx vite build --emptyOutDir false` | 通过（15086 modules） |
| 后端 `pytest -q` | 664 passed、1 skipped（含新增 `test_cookie_meta.py`） |
| 扩展 `cookies.spec.ts` | 5 用例通过（借用前端 vitest 环境验证，扩展目录未安装 node_modules） |

**待人工确认**：T-01/T-03/T-06/T-07/T-08/T-09/T-13 的实际界面与端到端手工验收；扩展构建需在已安装 pnpm 依赖的环境执行 `pnpm build`；如需发布安装包，再走既有 CI 11c 冒烟门禁。

### r6 实机反馈修复记录（2026-12-30，提交 `ad66dcf`）

r5 安装包用户实机测试暴露 4 个问题，均已在源码定位并修复：

| 问题 | 根因 | 修复 |
|---|---|---|
| B站有 Cookie 仍走音频转录 | `player/wbi/v2` 被风控返回 `-412 request was banned`，yt-dlp 兜底也未拿到字幕 | `bilibili_subtitle.py` 在 `-403/-352/-412` 时自动回退 `/x/player/v2`，并补拉合并分批 AI 字幕；本机真实 Cookie 实测拿到 726 段完整字幕 |
| 原文时间戳点击无反应 | 后端文档接口返回 `source_url`，前端 `normalizeDocument` 只读 `video_url`，导致 `doc.videoUrl` 为空不生成链接 | `workspace.ts` 补 `raw.source_url` 映射，并加联动单测 |
| 问答「索引失败，请重试」 | PyInstaller 漏收 `chromadb.telemetry.product.posthog` / `chromadb.api.rust`（importlib 动态加载） | `build.bat` / `build.sh` 加 `--collect-all chromadb`；CI 11c 增加 `/api/chat/index` 冒烟门禁（旧包会返回 `code=500000`，新包必须 `code=0`） |
| 分享文案与地址栏链接不兼容 | 整段粘贴含中文标题/口令，`detect_platform` 与 `extract_video_id` 直接处理原文；抖音短链未 resolve | 前后端统一 `extract_video_url_from_text` / `extractUrlFromText`，`extract_video_id` 支持 `v.douyin.com` 短链，提交后回填纯链接 |

---

*本方案为产品设计参考，具体实施请结合公司合规与法务要求确认。*
