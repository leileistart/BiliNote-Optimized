# Pageboy 2.0.2 修复清单（2027-01-01）

针对 2.0.1 实机反馈的飞书推送问题 + 之前发现未改的遗留 + 飞书接入「小白友好」改造。

## 一、飞书文档不进文件夹（根因 + 修复）

- 实机对照实验（真实应用凭证、同一 folder_token）：
  - `POST /docx/v1/documents?folder_token=xxx`（query 参数，旧写法）→ 返回 `code:0`，但**文档不在文件夹里**（飞书静默忽略，落到应用空间）；
  - 同接口把 `folder_token` 放进 JSON **body** → 文档真的进文件夹（parent_token 正确）。
- 修复 `feishu_create_document`：folder_token 改放 body；留空 = 应用根目录（合法）。
- 新增 `normalize_feishu_folder_token`：整条文件夹链接 / 带 query 链接 / 纯 token 都能截取。
- 推送后回读校验 `feishu_folder_check`：列文件夹确认文档落位；不在 → warning；应用缺 `drive:drive` → 明确提示开权限（不阻断推送）。

## 二、之前发现未改的遗留（一并修）

- token 失效处理顺序错误：`feishu_create_document` 原本把 99991663 写进「无文件夹权限」分支，token 过期会误报权限不足且不重试 → 调整顺序，401/99991663/99991661 先强刷 token 重试 1 次（防无限递归）。
- `_feishu_send_batch` 写正文 token 过期原本直接报错 → 同样自动强刷重试 1 次。
- 向导文案笔误：「四个权限」却只列两个 → 改为两个（`docx:document` + `drive:drive`）。
- 推送记录列表显示 UUID（用户看不懂）→ 保留原样（需后端补标题，暂不扩 scope）。
- `backend/pageboy.db` 被 git 跟踪 → 移出跟踪（`git rm --cached`）并入 `.gitignore`。

## 三、飞书接入「小白友好」改造

- 新增推送类型 **飞书群消息（`feishu_bot`）**：飞书群自定义机器人 Webhook，1 个输入框、30 秒接入、不用去开放平台建应用。推送的是消息（标题 + 最多 3 条要点 + 来源），不是云文档。
  - 后端 `feishu_bot_push`：兼容新版 `{code,msg}` 与旧版 `{StatusCode,StatusMessage}` 返回；对 19024（自定义关键词）/19021（签名校验）/19022（IP 白名单）给出可执行人话提示。
  - 前端 `Push.tsx` / `PushSheet.tsx`：新增类型卡片（标「最简 · 30 秒」）、3 步说明、测试/推送文案区分。
- 飞书云文档配置表单新增 **「快捷粘贴」**：把开放平台「凭证与基础信息」页的 App ID + App Secret（以及文件夹链接）整段复制粘进来，自动识别填入；`src/lib/pushPaste.ts` 承载解析逻辑 + 4 例单测。
- 向导重排为「两条路」：先讲 30 秒群消息，再讲 5 分钟自建应用（含最新实测结论：`drive:drive` 未开时文档会落应用空间）。

## 四、验证

- 后端：`pytest tests/ -k "push or feishu or router"` → 48 passed；其中 `test_push_feishu_folder.py` 新增至 26 例（含 token 重试、群机器人、缺 scope 警告）。
- 前端：`tsc --noEmit` 通过；`vitest run` 50 passed（新增 `pushPaste.test.ts` 4 例）。
- 实机：`feishu_push` 真实创建文档 → `in_folder: true`（文件夹内可见《书童修复验证（可删）》）。
