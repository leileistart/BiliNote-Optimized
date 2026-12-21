# BiliNote Agent 化可行性方案

> 基线：`integration/note-style-device`（head `df0d513`）。本文只做方案与取舍，不改业务代码。
> 目标：让 Codex / Claude Code / Trae / 豆包工作 / WorkBuddy 这类 agent 把一条视频或播客链接交给本地 BiliNote，跑完转写与笔记生成后，再把结果推回用户手机。

---

## 0. 结论速览

1. **现有接口已经够 agent 跑通最小闭环，但只够「本机、无鉴权、不取消」的那一种形态。**
   `POST /api/capture` 会同步返回 `task_id`，`GET /api/task_status/{id}` 可以被外部无限轮询，`result.markdown` 给的是 Markdown 全文。缺的是：机器友好的错误契约（HTTP 恒 200）、未知任务 404、运行时取消、笔记文件路径、以及**任何鉴权**。
2. **推荐路线：A（CLI）→ B（MCP），C（收件箱）暂不做。**
   A 是 B 的底座（MCP server 内部就是调同一批 HTTP），先做 A 的投入不会浪费；B 才是「agent 一句话就能用」的形态。C 是另一个产品方向（被动收件箱），运维门槛最高、与「agent 主动提交」的诉求正交，放到有真实需求再做。
3. **B 不需要重写后端**，只需要一层 `/api/agent/*` 薄封装 + 一个独立 stdio 进程；真正需要重构的是**任务队列（进程内线程池，重启即断）**和**运行中任务的取消**，这两件事在 P2 之前不做也能上线，但必须写进已知限制。
4. **安全上必须先动一刀：当前默认监听 `0.0.0.0` 且全站无鉴权。**
   一旦进了公共 Wi-Fi，同网段任何人都能读走全部笔记、读到下载 Cookie 明文、上传任意文件、烧掉 LLM 额度。建议先把默认绑定改为 `127.0.0.1`，局域网/远程能力改成显式开启 + 令牌，再谈 MCP 和公网。
5. **「推回手机」当前只能看状态，看不到结果。**
   最低成本且值得做的是「任务完成 → IM 群机器人一条文本 + 局域网笔记链接」，复用已有的 webhook 通道；Web Push / 自建 App 不建议做。

工期（不含重构）：P0 安全收敛 + CLI ≈ 1.5–2 人日；P1 agent 接口 ≈ 2–3 人日；P2 MCP ≈ 2–3 人日；P3 手机回流 ≈ 2–3 人日。**做到「agent 直接可用」约 5–8 人日**。

---

## 1. 现状盘点：能支撑什么、缺什么

### 1.1 与 agent 相关的接口面

| 接口 | 位置 | 鉴权 | 对 agent 的可用性 |
| --- | --- | --- | --- |
| `POST /api/generate_note` | [note.py#L477-L593](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/routers/note.py#L477-L593) | 无 | 需自带 `model_name` + `provider_id`；转写未就绪时返回 `code=300102` |
| `POST /api/capture` | [capture.py#L272-L336](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/routers/capture.py#L272-L336) | Bearer 令牌 + 仅局域网 | **唯一 agent 级入口**：无需模型参数、真实 HTTP 状态码 |
| `GET /api/task_status/{id}` | [note.py#L692-L780](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/routers/note.py#L692-L780) | 无 | 读磁盘状态文件，成功时带 `result.markdown` |
| `GET /api/tasks` / `batch_status` / `{id}` | [tasks.py#L57-L124](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/routers/tasks.py#L57-L124) | 无 | 读 SQLite，带 `document_id` / `has_document` |
| `POST /api/tasks/{id}/cancel` | [tasks.py#L127-L142](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/routers/tasks.py#L127-L142) | 无 | 只能取消 `PENDING`，运行中直接 409 |
| `POST /api/tasks/{id}/retry` | [tasks.py#L145-L173](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/routers/tasks.py#L145-L173) | 无 | 依赖参数快照，可用于失败重跑 |
| `DELETE /api/tasks/{id}` | [tasks.py#L176-L223](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/routers/tasks.py#L176-L223) | 无 | 连带清理产物与上传源文件 |
| `GET /api/documents/{id}` | [library.py#L91-L100](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/routers/library.py#L91-L100) | 无 | 返回 `content`（Markdown 全文） |
| `POST /api/knowledge/export/{id}` | [knowledge.py#L125-L134](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/routers/knowledge.py#L125-L134) | 无 | 导出到 Obsidian vault，返回 `file_path` |
| `POST /api/knowledge/briefing/run` | [knowledge.py#L157-L190](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/routers/knowledge.py#L157-L190) | 无 | 手动生成日报/周报并发 webhook |
| `GET /api/task_stream/{id}` (SSE) | [note.py#L783](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/routers/note.py#L783) | 无 | 可流式读进度，无鉴权、无背压约定 |
| `GET /capture` | [capture.py#L828-L837](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/routers/capture.py#L828-L837) | 无 | 手机投递页，纯 HTML |

**「无鉴权」是字面意思**：`app/__init__.py` 里 10 个 router 全部 `include_router(..., prefix="/api")`，没有任何 `dependencies=`（[app/__init__.py#L14-L27](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/__init__.py#L14-L27)）；全局也没有鉴权中间件（[main.py#L148-L176](file:///workspace/BiliNote-Optimized-1zxf862h/backend/main.py#L148-L176) 只挂了 CORS / GZip / 静态目录）。CORS 白名单只约束浏览器，`curl` 与本地进程完全不受影响。

### 1.2 逐条核对

**① 投递接口是否同步返回 task_id —— 是，且 `capture` 比 `generate_note` 更适合 agent。**

- `POST /api/capture` 在后台任务入队**之前**就组装好响应：`payload` 里带 `task_id`、`platform`、`status`、`deduped`、`status_url`（[capture_service.py#L374-L385](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/services/capture_service.py#L374-L385)），由路由直接 `R.success`（[capture.py#L336](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/routers/capture.py#L336)）。同一视频已有未完成任务时返回已有 `task_id` 并置 `deduped=True`，**天然幂等**，这对 agent 重试很关键。
- `POST /api/generate_note` 同样同步返回 `{"task_id": ...}`（[note.py#L591](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/routers/note.py#L591)），但它**要求客户端自己选模型**（`model_name` / `provider_id` 必填），并在入队前做转写模型就绪门禁（[note.py#L491-L508](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/routers/note.py#L491-L508)）——未就绪时返回 HTTP 200 + `code=300102`，agent 若只判断 HTTP 状态就会误判成功。
- 排序结论：**agent 默认走 `/api/capture`**（它内部用 `resolve_default_model` 从 SQLite 取第一个可用供应商，[capture_service.py#L142-L175](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/services/capture_service.py#L142-L175)），`/api/generate_note` 只作为「需要精细控制笔记类型/截图/本地文件」的高级通道。

**② 状态接口是否能被外部轮询 —— 能，但契约对机器不友好。**

`GET /api/task_status/{task_id}` 无副作用、无鉴权、可直接 GET 轮询，成功时把 `result`（含 `markdown` / `transcript` / `audio_meta`）塞进响应（[note.py#L713-L732](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/routers/note.py#L713-L732)）。问题在语义：

- **未知 `task_id` 返回 `PENDING` 而不是 404**（[note.py#L775-L780](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/routers/note.py#L775-L780)）。agent 拼错一个字符就会无限等下去。这是接入方最容易踩的坑。
- **失败也返回 HTTP 200 + `code=0`**（[note.py#L741-L756](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/routers/note.py#L741-L756)，注释里明确说了为什么这么做）。机器必须以 `data.status` 为准，不能看 `code`。
- **两套状态源会打架**：`task_status` 读磁盘 `{task_id}.status.json`，`/api/tasks` 读 SQLite。重启后 `task_recovery` 把 DB 标成 `INTERRUPTED`（[task_dao.py#L636](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/db/task_dao.py#L636)），但状态文件被改写成 `FAILED`（[task_recovery.py#L76-L89](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/services/task_recovery.py#L76-L89)）。同一个任务，两个接口给出两个终态。
- 没有 `Retry-After`、没有长轮询、SSE 也无鉴权；前端自己定的是 3s 轮询，agent 也应按 3–5s 起步并封顶次数。

**③ 是否有鉴权 —— 除 `/api/capture` 外全部没有。**

- `/api/capture` 的三道闸门是：总开关（[capture.py#L279-L285](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/routers/capture.py#L279-L285)）→ 仅局域网来源（[capture.py#L287-L292](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/routers/capture.py#L287-L292)）→ 滑动窗口限流（[capture.py#L294-L300](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/routers/capture.py#L294-L300)）→ Bearer 令牌（[capture.py#L302-L312](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/routers/capture.py#L302-L312)）。令牌只存 sha256 + 前缀，默认 180 天有效，单条记录（[capture_token.py#L53-L72](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/services/capture_token.py#L53-L72)、[#L98-L117](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/services/capture_token.py#L98-L117)）。
- 其余接口（含读笔记全文、删笔记、读下载 Cookie 明文、改代理与转写配置、上传文件）**一律裸奔**，细节见第 4 节。

**④ 有没有取消 / 删除 —— 有删除，取消是半残。**

- 删除齐全：`DELETE /api/tasks/{id}`（终态才允许，运行中 409，[tasks.py#L183-L196](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/routers/tasks.py#L183-L196)）、`DELETE /api/documents/{id}`、旧接口 `POST /api/delete_task`。删除会走 `cleanup_task` 清缓存/产物/截图/独占上传源文件（[task_storage.py#L214-L266](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/services/task_storage.py#L214-L266)）。
- 取消只对 `PENDING` 生效：`task_dao.cancel_task` 一旦发现状态在 `ACTIVE_STATUSES` 就返回 `running`（[task_dao.py#L479-L484](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/db/task_dao.py#L479-L484)），路由映射成 409「任务已开始执行，无法取消」（[tasks.py#L135-L136](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/routers/tasks.py#L135-L136)）。而生成链路上**没有协作取消检查点**——`run_note_task` 只在开工前查一次 `is_task_cancelled`（[note.py#L272-L278](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/routers/note.py#L272-L278)），下载/转写/总结中途都没有回头查。对 1–2 小时的长视频，agent 提交后发现链接错了，**唯一办法是杀掉后端进程**。

**⑤ 结果能不能拿到 Markdown 原文与文件路径 —— 原文能，路径不能。**

- 原文两条路都通：`/api/task_status` 的 `data.result.markdown`；或先拿 `document_id`（`document_id == task_id`，[document_dao.py#L228-L229](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/db/document_dao.py#L228-L229)）再 `GET /api/documents/{id}` 取 `content`（[document_dao.py#L133-L134](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/db/document_dao.py#L133-L134)）。
- 附带还有 `result.transcript.full_text` 和分段，agent 可以直接拿去二次加工（这是「办公 agent」场景的关键物料）。
- **没有任何接口返回笔记文件的磁盘路径**。`{task_id}_markdown.md` 确实落盘（[note.py#L388](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/routers/note.py#L388)），但只作为中间缓存，没暴露。唯一带 `file_path` 的是知识库导出结果（vault 内的 `.md`，[knowledge_export.py#L920-L928](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/services/knowledge_export.py#L920-L928)）。
- 反面：`result.audio_meta.file_path` 把**本地音频绝对路径**一并吐出来了，属于不必要的路径泄漏。

### 1.3 缺口清单（按阻塞程度）

| 级别 | 缺口 | 证据 | 影响 |
| --- | --- | --- | --- |
| P0 | 全站无鉴权 + 默认 `0.0.0.0` | [main.py#L186-L190](file:///workspace/BiliNote-Optimized-1zxf862h/backend/main.py#L186-L190)、[.env.example](file:///workspace/BiliNote-Optimized-1zxf862h/.env.example#L18) | 局域网内任何人可调用全部能力 |
| P0 | 无「机器可读」的提交/状态契约 | [note.py#L775-L780](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/routers/note.py#L775-L780) | 未知 id 返回 PENDING，agent 死等 |
| P1 | 运行中任务不可取消 | [task_dao.py#L479-L484](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/db/task_dao.py#L479-L484) | 长任务无法止损 |
| P1 | 无笔记文件路径 / 无 `markdown_path` | 全文见 1.2 ⑤ | agent 无法把文件挂到自己的工作目录 |
| P1 | 状态双源（磁盘 vs SQLite）不一致 | [task_recovery.py#L76-L89](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/services/task_recovery.py#L76-L89) | 重启后终态矛盾 |
| P1 | `capture` 不支持本地文件、不支持自定义参数 | [capture_service.py#L335-L354](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/services/capture_service.py#L335-L354) | 播客本地音频须走两步上传 |
| P2 | 任务队列是进程内线程池，重启即丢 | [task_serial_executor.py#L9-L23](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/services/task_serial_executor.py#L9-L23)、[task_run_registry.py#L10-L11](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/services/task_run_registry.py#L10-L11) | 无法做成「后台待办」 |
| P2 | 单令牌、无作用域、仅覆盖 `capture` | [capture_token.py#L53-L72](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/services/capture_token.py#L53-L72) | 无法区分「只读 agent」与「管理员」 |
| P2 | Docker 部署下 `/capture` 不可达 | [docker-compose.yml](file:///workspace/BiliNote-Optimized-1zxf862h/docker-compose.yml#L25-L26)、[nginx/default.conf](file:///workspace/BiliNote-Optimized-1zxf862h/nginx/default.conf#L13-L25) | 后端仅 `expose`，nginx 只转发 `/`、`/api/`、`/static/` |

---

## 2. 三条路径对比

### A. 本地 HTTP + 一行命令（CLI 包装）

**做什么**：不改后端语义，只写一个薄客户端，把「选模型 / 拿令牌 / 轮询 / 取全文 / 导出」封装成 `bilinote submit|wait|get|export`。

```
bilinote submit https://www.bilibili.com/video/BV1xx411c7mD --type tutorial --depth deep
# → {"task_id": "...", "deduped": false}
bilinote wait <task_id> --timeout 1800      # 每 3s 轮询，终态退出码 0/2/3
bilinote get <task_id> --out note.md        # 写 Markdown 到本地文件并打印路径
```

**需要的改动**

| 类型 | 内容 |
| --- | --- |
| 新增文件 | `backend/cli/bilinote.py`（argparse，仅依赖 `httpx`，不 import 任何重依赖）、`backend/cli/client.py`、`backend/tests/test_cli.py` |
| 新增路由 | **零**。首版直接调 `/api/capture` + `/api/task_status` + `/api/documents` |
| 鉴权 | 复用 `blc_` 令牌：`BILINOTE_TOKEN` 环境变量或 `~/.bilinote/token` |
| 配置 | 令牌可通过 `POST /api/capture/token` 生成（[capture.py#L148-L156](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/routers/capture.py#L148-L156)），CLI 只读不写 |
| 风险控制 | 客户端侧补三件事：未知 id 视为错误（别信 PENDING）、`data.status` 判终态、`code!=0` 统一抛中文错误 |

**代价**：1.5–2 人日（CLI 骨架 0.5、轮询与终态映射 0.5、本地文件/导出 0.3、测试与文档 0.5）。
**能不能做**：**能，今天就能做，零后端改动**。
**风险**：低。唯一硬约束是 `capture` 的「仅局域网」判定——agent 跑在同一台机器上是 `127.0.0.1`，属私网，放行（[capture_service.py#L252-L273](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/services/capture_service.py#L252-L273)）；但如果后端在 Docker 里而 agent 在宿主机，需要额外确认来源地址（见 4.3）。

### B. MCP server（本地 stdio / 可选 http）

**做什么**：把同样的能力封装成 4 个 MCP 工具，Claude Code / Trae 这类客户端在会话里直接调用：

| 工具 | 语义 |
| --- | --- |
| `submit_video` | 入参 `url` / `note_style_type` / `note_depth` / 可选 `idempotency_key`；返回 `task_id` 与轮询提示 |
| `get_status` | 返回 `status` / `stage` / `progress` / 是否终态 / 失败三段中文文案 |
| `get_note` | 返回 Markdown 全文 + `document_id` + `markdown_path`；可选 `include_transcript` |
| `export_to_vault` | 调 `/api/knowledge/export/{document_id}`，返回 vault 内 `file_path` |

**需要的改动**

| 类型 | 内容 |
| --- | --- |
| 新增文件 | `backend/integrations/mcp_server.py`（stdio JSON-RPC）、`backend/integrations/agent_api.py`、`backend/tests/test_agent_api.py`、`backend/tests/test_mcp_tools.py` |
| 新增路由 | `POST /api/agent/tasks`（内部复用 `capture_service.enqueue_capture`，但**放开本地文件**与 `screenshot/link/quality_tier` 透传）、`GET /api/agent/tasks/{id}`（DB + 状态文件合并，未知 id → 404，终态显式 `terminal: true`）、`GET /api/agent/tasks/{id}/note`（`markdown` + `markdown_path` + `document_id`）、`POST /api/agent/tasks/{id}/cancel`（运行中返回明确 409 或 202 已受理） |
| 鉴权 | 把现有令牌校验抽成 FastAPI 依赖 `require_agent_token(scope)`，只挂在 `/api/agent/*`，**不动**现有前端路由，避免破坏 Web/插件 |
| 依赖 | 二选一：官方 `mcp` Python SDK（需在 `requirements.txt` 加一行并锁版本）或 ~200 行手写 stdio JSON-RPC（零新依赖）。**建议手写**：只有 4 个工具，SDK 带来的版本漂移不值得 |
| 风险控制 | `get_note` 默认裁剪 transcript（全文可能几万字），避免撑爆 agent 上下文；`markdown_path` 指向 `NOTE_OUTPUT_DIR` 下的稳定副本 |

**代价**：4–6 人日（`/api/agent/*` 与鉴权依赖 1.5、MCP 骨架与 4 工具 1.5、stdio 手测与客户端配置样例 1、测试 1、文档 0.5）。
**能不能做**：**能，但前提是先做 A 的客户端层与 P0 的安全收敛**；否则等于把一堆无鉴权接口再包一层。
**风险**：中。MCP 客户端之间对「长任务」没有共识——Claude Code 一次工具调用有超时，`submit_video` 必须**立即返回**、由模型自己决定后续轮询，不能在工具里 `wait` 到成功。这一点如果设计错，所有支持 MCP 的客户端都会「调用超时」。

### C. 反向：BiliNote 主动监听收件箱

**做什么**：agent 只负责往某个收件箱写一条链接（本地目录 `.md/.txt`、飞书多维表格、Notion 数据库、IM 消息），BiliNote 轮询/订阅后自行生成。

**需要的改动**

| 类型 | 内容 |
| --- | --- |
| 新增文件 | `backend/services/inbox_watcher.py`（daemon 线程，参考 [knowledge_scheduler.py#L90-L99](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/services/knowledge_scheduler.py#L90-L99) 的形态）、`backend/services/inbox_sources/{local_dir,feishu,notion}.py`、`backend/tests/test_inbox_watcher.py` |
| 新增路由 | `GET/PUT /api/inbox/config`、`POST /api/inbox/scan`（手动触发一次）、`GET /api/inbox/items` |
| 新增表 | 收件箱游标（已处理 id / 文件 mtime / hash），需要一张 `inbox_items` 表或 `app_meta` 键 |
| 鉴权 | 本地目录版零鉴权即可（本机读写）；IM/Notion 版要存 OAuth token（**注意：不要与模型 Key 混放**，建议独立表并支持作废） |
| 配置 | 需要在 `lifespan` 里 start/stop watcher，参考 [main.py#L125-L139](file:///workspace/BiliNote-Optimized-1zxf862h/backend/main.py#L125-L139) |

**代价**：本地目录版 3–4 人日；接一个 IM/Notion 源再 +4–8 人日（OAuth、字段映射、去重、错误重投）。合计 5–8 人日，且**运维成本最高**。
**能不能做**：能做，但收益最窄。
**风险**：高。① 收件箱里的「一条链接」没有请求上下文，失败后 agent 无法得知，等于把同步问题退化成对账问题；② 需要长期驻留的后台循环，与当前「进程内线程 + 重启即断」的架构叠加，会产生「看起来在跑其实已死」的僵尸订阅；③ 多源接入是持续维护成本（飞书/Notion API 变更）。

### 2.4 三者对比与结论

| 维度 | A. CLI | B. MCP | C. 收件箱 |
| --- | --- | --- | --- |
| 后端改动 | 零 | 4 个路由 + 1 个依赖 | 4 个路由 + 1 张表 + 1 个后台循环 |
| 工作量 | 1.5–2 人日 | 4–6 人日 | 5–8 人日 |
| agent 侧接入成本 | 低（执行一条命令） | 最低（配一次 JSON，之后自然语言） | 最低（但 agent 拿不到结果） |
| 失败可见性 | 好（命令有退出码） | 好（工具返回结构化错误） | **差**（异步、无回执） |
| 与现有架构冲突 | 无 | 无（薄封装） | 有（依赖常驻循环） |
| 主要风险 | 配置令牌这一步仍有摩擦 | 长任务与客户端超时模型冲突 | 运维与 OAuth 维护 |
| 建议 | **先做** | **第二步做** | **暂不做** |

**结论：A 与 B 不是竞品，是同一栈的两层。** A 的 `client.py` 就是 B 的实现内核，先做 A 等于先把 B 的 60% 做掉；C 的价值在于「不装任何东西也能用」，但代价是把「agent 主动调用」变成「BiliNote 被动猜测」，与目标（agent 把链接交给 BiliNote 并拿回结果）方向相反。**推荐 A → B，C 只在出现「非技术同事也想投递」的真实需求时再评估，且优先做本地目录版。**

---

## 3. 结果回手机

### 3.1 `/capture` 页面现在能做什么

[`_CAPTURE_PAGE`](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/routers/capture.py#L342-L817) 是一个不依赖前端构建产物的独立 HTML 页，能力边界很清楚：

- **能**：投递链接（带笔记类型/深度）、保存令牌、看「最近投递」8 条（含状态标签、阶段、进度）、看本机 `localStorage` 里自己提交过的 10 条、通过 `/api/tasks/batch_status` 每 5s 刷新状态（[capture.py#L661-L687](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/routers/capture.py#L661-L687)）。
- **不能**：看不到笔记内容，也没有任何「打开笔记」的链接——`renderRecent` 只渲染标题与状态（[capture.py#L573-L592](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/routers/capture.py#L573-L592)），后端返回的 `status_url` 前端根本没用。
- **还有一个部署级坑**：Docker Compose 下后端只 `expose` 8483、不映射到宿主机（[docker-compose.yml#L37-L41](file:///workspace/BiliNote-Optimized-1zxf862h/docker-compose.yml#L37-L41)），nginx 只转发 `/`、`/api/`、`/static/`（[nginx/default.conf](file:///workspace/BiliNote-Optimized-1zxf862h/nginx/default.conf#L12-L25)），`/capture` 会落到前端 SPA 的 `index.html`。**即手机投递页在 Docker 部署下事实上是废的**，只有 `python main.py` 直跑才可达。

所以回答「现有 `/capture` 页面能不能直接看历史和结果」：**历史（状态）能看，结果不能看。**

### 3.2 四条「真正推到手机」的路径

| 方案 | 门槛 | 延迟 | 值不值得 |
| --- | --- | --- | --- |
| ① 任务完成 → IM 群机器人（飞书/企微/Telegram） | 低：已有 `knowledge_webhook` 的通用文本结构 | 实时 | **值得，P3 首选** |
| ② 每日/周报定时推送 | **最低**：调度器 + webhook 全都现成 | 一天 | **顺手做**，但不解决「单条笔记完成」 |
| ③ 局域网页面 + Web Push / 浏览器通知 | 高：需 HTTPS、Service Worker、iOS 还要 PWA 安装 | 实时 | 不建议 |
| ④ 自建 App / 小程序 / 邮件 | 很高：分发、审核、账号体系 | 实时 | 不做 |

**① 的现成基础比想象中多**：`knowledge_webhook.build_briefing_payload` 已经产出一份**同时兼容飞书、企业微信、钉钉**的 body（`msg_type` + `msgtype` 双写，[knowledge_webhook.py#L146-L161](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/services/knowledge_webhook.py#L146-L161)），配置只有一个 `webhook_url`（[knowledge.py#L55-L66](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/routers/knowledge.py#L55-L66)）。缺的是**事件源**：目前只有「简报生成」和「知识库导出」两处会推。

**必须注意的不一致**：导出 webhook 发的是**裸 JSON**（`{"event": "knowledge.export", ...}`，[knowledge_export.py#L932-L940](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/services/knowledge_export.py#L932-L940)），没有 `msg_type` 包装，飞书/企微机器人会直接 400。也就是说「笔记生成完自动导出」这条链路的 webhook 目前**推不到 IM**，只在自建消费端可用。要做手机回流，得先把这层 payload 统一。

**推荐做法（P3）**：在 `run_note_task` 成功分支末尾加一个 `notify_task_done(task_id, title, summary, document_id)`，走与简报相同的 `post_payload`，正文为「标题 + 3 条要点 + `http://<局域网IP>:8483/api/documents/<id>`（或前端 `/library/<id>`）」。局域网链接只在手机与电脑同网时有效——这是可接受的取舍，因为「推到手机」的真实诉求是**知道跑完了 + 能点开看**，而不是离线全文。

---

## 4. 安全边界（必须先定，再谈集成）

### 4.1 现状：默认暴露面比多数人以为的大

- 默认 `BACKEND_HOST=0.0.0.0`（[main.py#L186-L190](file:///workspace/BiliNote-Optimized-1zxf862h/backend/main.py#L186-L190)、[.env.example#L18](file:///workspace/BiliNote-Optimized-1zxf862h/.env.example#L18)）。启动即监听所有网卡。
- 除了 `/api/capture`，**全站零鉴权**。
- 一旦用户接进咖啡厅/共享办公/校园网，**同网段任何设备**（含被入侵的 IoT、别人的笔记本）只要扫到 8483，就能：

| 能力 | 接口 | 后果 |
| --- | --- | --- |
| 读全部笔记正文 | `GET /api/documents`、`/api/documents/{id}`、`/api/task_status/{id}` | 隐私内容外泄 |
| 读下载 Cookie **明文** | `GET /api/get_downloader_cookie/{platform}`（[config.py#L29-L36](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/routers/config.py#L29-L36)） | B 站/小红书账号可被冒用 |
| 上传任意文件 | `POST /api/upload`（[note.py#L465-L474](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/routers/note.py#L465-L474)）：无大小限制、文件名不净化、落在被静态挂载的 `uploads/`（[main.py#L175-L176](file:///workspace/BiliNote-Optimized-1zxf862h/backend/main.py#L175-L176)） | 磁盘打满 / 放置可下载文件 |
| 烧 LLM 额度 | `POST /api/generate_note`、`/api/capture`（若有令牌） | 直接经济损失 |
| 删数据 | `DELETE /api/documents/{id}`、`DELETE /api/tasks/{id}` | 不可逆 |
| 改运行配置 | `POST /api/proxy_config`、`/api/transcriber_config`、`/api/system_capabilities/safe_mode` | 服务降级/被劫持到恶意代理 |

对照一下：`/api/image_proxy` 反而是全仓最讲究的接口——白名单域名 + 指定 Referer（[note.py#L167-L197](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/routers/note.py#L167-L197)）。**同一个仓库里，图片代理比笔记正文和 Cookie 更安全**，这个反差本身就是当前鉴权缺位的证据。

### 4.2 令牌机制能否复用

**能复用，但不能照搬。** 现有 `blc_` 令牌的优点是存 sha256、常量时间比较、有 TTL、有最近使用时间（[capture_token.py#L98-L117](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/services/capture_token.py#L98-L117)）；不足是：

1. **单令牌**：轮换即让所有设备失效，无法给「手机」「Claude Code」「Trae」各发一个。
2. **无作用域**：拿到就能投递，也能（如果扩展到别的路由）读写一切。
3. **只校验在 `capture` 路由内部**，不是可复用的 FastAPI 依赖。

**建议演进**：保留同一张表/同一套哈希逻辑，增加 `name`、`scope`（`submit` / `read` / `admin`）、`last_used_at`、`revoked_at`，并把校验抽成 `Depends(require_scope("submit"))`。**只挂到 `/api/agent/*` 与 `/api/capture`**，现有 Web/插件继续免鉴权直连 127.0.0.1，避免把前端和插件一起改崩。

### 4.3 远程 agent 走公网需要什么

远程（云端 Codex/WorkBuddy 调用家里的 BiliNote）不是「加个令牌」就能解决的，至少需要：

1. **不直接做端口映射**。公网 IP + 8483 会在数小时内被扫描器发现。
2. **隧道或反代**：Tailscale（推荐，身份在隧道层，agent 侧装一个 client 即可）/ Cloudflare Tunnel（可叠 Access）/ frp。
3. **反代层鉴权 + TLS**：即使走隧道，也建议在 nginx 层加 `auth_request` 或 Bearer 校验，与后端令牌形成双因子。
4. **限流**：`/api/capture` 的限流是**进程内滑动窗口**（[capture_service.py#L178-L211](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/services/capture_service.py#L178-L211)），重启清零、多 worker 失效，公网场景必须换成反代层限流。
5. **来源判定会失效**：`is_lan_client` 在反代后面看到的 `client.host` 是反代自身（通常是私网），**等于放行**。所以公网暴露时不能指望这层兜底，必须靠令牌 + 反代鉴权。

**明确推荐：默认仅 `127.0.0.1`。**

- 默认 `BACKEND_HOST` 改为 `127.0.0.1`；需要手机投递时显式设置 `BILINOTE_LAN=1`（或 `BACKEND_HOST=0.0.0.0`）并打印一条安全告警。
- 局域网模式启动时，日志里明确写出「所有 `/api/*` 对同网段无鉴权开放」。
- Docker 场景由 nginx 统一入口，`/capture` 单独加 `allow 192.168.0.0/16; deny all;` 这类网段限制。

这是本次方案里**唯一建议「先改代码、后做功能」的一项**——它和 agent 集成无关，但 agent 集成（尤其 MCP 会长期驻留、频繁调用）会显著放大现有风险。

---

## 5. 推荐路线与验收标准

### P0：安全收敛 + CLI（1.5–2 人日）

**做什么**

1. `BACKEND_HOST` 默认改 `127.0.0.1`，新增显式局域网开关；启动日志打印暴露面。
2. `/api/upload` 加大小上限 + 文件名净化（对齐 `/api/capture` 的 body-limit 中间件，[capture.py#L94-L142](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/routers/capture.py#L94-L142)）。
3. `backend/cli/bilinote.py`：`submit` / `wait` / `get` / `status` 四个子命令。

**为什么先做这个**：投入最小、风险最低，且立刻能验证「agent 能不能跑通一条链接」。CLI 同时是 P1/P2 的测试夹具。

**验收标准**

- 在空库环境：`bilinote submit <bilibili 链接>` 返回 `task_id`，`bilinote wait` 在终态退出，`bilinote get` 写出非空 `.md`。
- 非本机地址访问 `/api/capture` 返回 403；默认启动时 `curl http://<局域网IP>:8483/api/sys_health` **连不上**。
- `bilinote wait` 对不存在的 `task_id` 在 3 次轮询内以退出码非 0 报错（**不能**等满超时——这条专门防 1.2② 的 PENDING 陷阱）。
- 新增 pytest 用例全绿（离线，参考 [tests/conftest.py](file:///workspace/BiliNote-Optimized-1zxf862h/backend/tests/conftest.py#L24-L36) 的临时库/临时目录模式）。

### P1：agent 专用接口（2–3 人日）

**做什么**：`/api/agent/tasks`（提交，支持 `idempotency_key`、本地文件、`screenshot`/`quality_tier` 透传）、`/api/agent/tasks/{id}`（合并 DB + 状态文件，未知 id → 404，`terminal` 布尔）、`/api/agent/tasks/{id}/note`（`markdown` + `markdown_path` + `document_id`，transcript 可选）、`/api/agent/tasks/{id}/cancel`；令牌抽成带 scope 的依赖。

**为什么需要**：不是「再包一层」，而是修 1.3 里三个 P0/P1 缺口——否则每个接入方都要自己实现「不信 PENDING、不看 code 看 data.status、猜终态」。

**验收标准**

- `GET /api/agent/tasks/<随机 uuid>` 返回 404（不是 PENDING）。
- 成功任务返回 `terminal=true`、`markdown_path` 指向真实存在的文件、`document_id` 可直接喂 `/api/documents/{id}`。
- 运行中任务 `cancel` 返回 202 并且**在下一个阶段切换点真的停下**（若本阶段实现不了协作取消，必须返回 409 且在响应体写明「当前版本不支持中止运行中任务」——不允许静默返回 200）。
- 无令牌调用 `/api/agent/*` 返回 401；`scope=read` 的令牌调 `submit` 返回 403。
- 契约测试覆盖：404、401、403、409、终态字段、`markdown_path` 存在性。

### P2：MCP server（2–3 人日）

**做什么**：`backend/integrations/mcp_server.py`，stdio + 4 工具（`submit_video` / `get_status` / `get_note` / `export_to_vault`），`submit_video` **立即返回**；附 Claude Code 与 Trae 的配置样例。

**验收标准**

- 在 Claude Code 里 `config` 加一条 stdio server 后，能用自然语言触发「把这条视频做成笔记」，工具调用链可见。
- 单次工具调用 P95 < 2s（不得在工具内阻塞等生成完成）。
- `get_note` 默认不返回 transcript；`include_transcript=true` 时才返回且做长度截断。
- 断网/后端未启动时，工具返回可读错误而非进程崩溃。

### P3：手机回流（2–3 人日，可选）

**做什么**：`notify_task_done` 复用 `post_payload` 推 IM 文本（标题 + 3 条要点 + 局域网链接）；修复导出 webhook 的 payload 兼容性；给 `/capture` 页补「最近笔记」卡片，并在 Docker 的 nginx 增加 `/capture` 转发。

**验收标准**

- 飞书/企微机器人能收到一条可读的完成通知（无 400）。
- 手机关闭 Wi-Fi 用流量时，页面明确提示「需与电脑同网」，不出现空白页。
- 通知里点开的链接在手机浏览器能渲染笔记。

### 5.1 哪些是当前架构不支持、需要重构的

| 事项 | 现状 | 何时必须重构 |
| --- | --- | --- |
| **任务队列是进程内的** | `BackgroundTasks` + `ThreadPoolExecutor(max_workers=3)`（[task_serial_executor.py#L9-L23](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/services/task_serial_executor.py#L9-L23)），执行租约是纯内存字典（[task_run_registry.py#L18-L56](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/services/task_run_registry.py#L18-L56)） | 重启即全部中断，只靠启动时扫库标记 `INTERRUPTED`（[task_recovery.py#L31-L44](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/services/task_recovery.py#L31-L44)）。**如果 agent 的使用形态是「丢一个任务就去做别的事」，这就不可接受** → 需要 DB 驱动的队列 + 独立 worker 进程（或复用已有 celery 依赖，requirements 里已在但未启用） |
| **取消无法中断运行中任务** | 只在开工前查一次取消标记 | 与上一条同批做；需要在下载/转写/总结的分块循环里插 `is_task_cancelled` 检查点 |
| **单进程假设** | 租约注释写明「只覆盖单进程部署」（[task_run_registry.py#L10-L11](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/services/task_run_registry.py#L10-L11)） | 一旦为 MCP 并发提高 `TASK_MAX_WORKERS` 或上多 worker，租约必须换文件锁/DB 行锁 |
| **状态双源** | 磁盘 `status.json` 与 SQLite `tasks` 各说各话 | P1 的 `/api/agent/tasks/{id}` 可以做合并层顶一阵；长期应以 DB 为唯一真相、状态文件降级为缓存 |
| **限流与调度都在进程内** | 滑动窗口（[capture_service.py#L178-L211](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/services/capture_service.py#L178-L211)）、日程调度 20s tick（[knowledge_scheduler.py#L90-L99](file:///workspace/BiliNote-Optimized-1zxf862h/backend/app/services/knowledge_scheduler.py#L90-L99)） | 只在需要公网/多实例时才是问题；单机自用可接受，但要在文档里写明「重启会漏掉一次定时简报」 |

**明确不需要重构的**：生成主链路（`NoteGenerator`）、下载器/转写器适配层、笔记库与知识库导出。agent 化只是给这条链路加「入口 + 出口」，不是换引擎。这也是本方案主张「薄封装、不重写」的依据。

---

## 6. 附：给接入方的三条硬约束

1. **先看 `data.status`，再看 `data.code`**。BiliNote 的业务错误几乎都是 HTTP 200。
2. **`task_id` 一定要来自提交响应**，不要自己拼；`/api/task_status` 对未知 id 返回 `PENDING`，用它是区分不了「排队中」与「写错了」的。
3. **默认只允许 `127.0.0.1`**。要让局域网/远程 agent 调用，必须显式打开并配合令牌；公网必须叠隧道 + 反代鉴权，不要端口直映射。
