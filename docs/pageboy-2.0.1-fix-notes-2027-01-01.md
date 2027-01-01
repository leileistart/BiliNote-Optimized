# Pageboy 2.0.1 修复清单（2027-01-01）

针对 2.0.0 安装版实机反馈的四类问题（推送弹窗样式崩坏 / 导出与 Word 失败 / 海报不知下载到哪 / 导出缺格式与保存位置选择）+ 海报内容结构重构。

## 一、根因与修复

### 1) 推送与集成弹窗表单退化为纯文本（CSS 作用域错位）
- 根因：`index.css` 里 `.field / .choice-grid / .choice / .fold-toggle / .sub-head` 全部写在 `.pb-gen` 作用域下；弹窗挂在 `.pb-set-presets > .pb-modal` 里，选择器匹配不上。
- 波及：推送弹窗、生成预设弹窗、批量入队表单；另外 `.pb-set-block` 在 CSS 里根本没有定义。
- 修复：表单原子样式提为全局类（`.field .choice .choice-grid .opt-row .sub-head .fold-toggle`），补 `.pb-set-presets` 页面内边距与 `.pb-set-block` 间距、`.choice:disabled`。

### 2) 点「Word」失败（前端请求路径 404）
- 根因：前端 `services/versions.ts` 调 `POST /api/library/export/docx`，后端真实路由是 `POST /api/export/docx` → 404 → 弹「Word 导出失败」。后端导出本身正常（实测 200，生成 99 段有效 docx）。
- 同根波及：`/api/library/documents/{id}/versions`（历史版本）、`/api/library/collections`（合集）全部 404。
- 修复：`versions.ts` / `collection.ts` 6 处路径去掉 `/library`；新增契约测试 `tests/test_frontend_route_contract.py` —— 静态解析后端路由表，扫描前端 services 的路径字面量，越界即红（静态解析避免其他测试往 sys.modules 塞 `app` 桩模块导致 import 失败）。

### 3) 导出 / 海报「没反应」「不知下载到哪」
- 根因：导出用 `<a download>` 静默落浏览器默认下载目录，且无成功提示；重名被浏览器改成 `-笔记 (5).md`；海报只弹「已下载」不显示路径。功能本身是成功的（实测 Downloads 里有 md 与近 1.1MB 前的海报 PNG）。
- 修复：统一 `lib/exporting.ts` + 原生保存对话框（新增 `tauri-plugin-dialog`，capabilities 加 `dialog:allow-save`）：
  - 桌面端每次导出先弹系统保存框（默认文件名 / 记忆上次目录 / 补后缀）→ 后端落盘到所选路径；
  - 导出完成弹「导出完成」框，显示完整路径 + 「打开文件」「打开所在文件夹」（新增 Rust 命令 `open_exported_file`、`reveal_in_explorer`）；
  - Web 端退回浏览器下载并在结果框明确写「默认在系统下载目录」；`download` 锚点改挂 DOM + 延迟 30s revoke。

### 4) 导出统一面板（含 Word）
- 阅读页工具栏去掉单独的「Word」按钮，「导出」打开 `ExportPanel`：`Markdown 笔记` / `Markdown 原文` / `Word 文档` / `长图海报`（选海报则打开预览抽屉）。
- 保留独立「海报」快捷按钮。

### 5) 后端导出落盘 API
- `POST /api/export/docx` 支持可选 `target_path`（校验绝对路径 / 目录存在 / `.docx` 后缀）；不带时保持旧行为落 `note_results/exports`。
- 新增 `POST /api/export/save-file`：`content`（UTF-8 文本）或 `data_url`（PNG base64）写到 `target_path`；仅放行 `.md` / `.png`，上限 60MB。
- 导出 Word 开头与首部元信息重复的「来源链接：…」行与同名 H1 标题去重。

### 6) 海报内容结构重构（产品评审后）
- 旧版：只取前 6 个 `##` 标题平铺成目录卡、双编号、超 6 节静默丢弃、底部裸露带 `spm_id_from` 的长链接。
- 新版：`lib/posterContent.ts` 四段式抽取：
  - 价值主张（第一节导语，可编辑）；
  - 要点 = 清洗标题（去「一、」「02.」序号，英文前置术语改「中文（英文）」）+ 一句要点（优先 `**用途**/**定义**/**结论**` 行，其次首段，再次首条列表），最多 8 条并提示「正文共 N 节，已取前 8 节」；
  - 模板自动判别：六成以上带序号 → `flow`（编号步骤卡），否则 `keypoints`（核心要点），可手动切换；
  - 来源清洗：去 `spm_id_from/vd_source/...` 追踪参数、取 BV 号、日期、搜索词、署名；
  - 侧栏逐条可改标题/要点/增删勾选，「恢复自动提取」一键还原。

## 二、验证

- 后端单测：全量通过（见 CI/本地记录；新增 `test_export_save_api.py` 6 例 + `test_frontend_route_contract.py` 1 例）。
- 前端单测：`vitest run` 46 passed（新增 `posterContent.test.ts` 8 例）。
- 前端生产构建：`vite build` / `vite build --mode tauri` 通过。
- 无头 Chromium 实机界面冒烟（vite preview + 真后端）：
  - 推送弹窗：3 个类型卡片、输入框 `1px` 边框 + 36px 高度（样式已恢复）；
  - 导出面板 → Word → 导出完成框正确显示保存路径；
  - 海报抽屉：8 条要点全部提取、标题去重、流程模板渲染正常（见截图）；
  - 预设弹窗样式同样恢复。
- Rust：新增命令已编写，本地 cargo check 因环境问题卡在 tauri-build 依赖 `vswhom` 链接（LNK2019，与本改动无关），需由 CI 最终验证。

## 三、遗留 / 注意事项

- Rust 侧新命令 `open_exported_file` / `reveal_in_explorer` 及 `tauri-plugin-dialog` 需重新跑一次 CI 出包确认。
- 需重新打 tag 发 2.0.1 安装包（含新的 dialog 插件权限）。
