# 书童 Pageboy 2.0.0 发布核对清单（2026-12-31）

九项功能（FR-20/21/25/29/28/30/34/35/23）代码层已全部落地并分批提交：
`f189009`（文档原型）→ `0b6a3d6`（FR-20/21 后端）→ `6ed127d`（FR-21/25 前端）→
`8c15633`（FR-29/28/30）→ `a83b41f`（FR-34/35）→ `ef91e91`（FR-23）→ `f24a5f6`（CI 门禁）。

## 已自动化的验收（CI / 本机已跑）

| 项 | 结果 |
|----|------|
| 后端全量 pytest | **769 passed / 1 skipped**（2.0 新增 59 条用例，r6 基线 669 之上） |
| 前端 `tsc --noEmit` | 0 错 |
| 前端 vitest | 38 / 38 |
| 前端 `vite build` | 通过 |
| 扩展 `pnpm build` | 未动扩展代码，沿用 r6 结论（发布前 CI 会再跑） |
| `pageboy-mcp.exe` 本机打包 | 29.5MB（onefile），stdio 冒烟 initialize + tools/list **7 工具全列** |
| CI 门禁 §18.3 第 1-10 条 | 已写进 `windows-installer.yml` 11c（extras block 断言 / presets≥4 / mcp stdio≥7 / import docx），失败阻断上传 |

## DoD 放行前还需实机确认（§18.4 故障注入，只做一次）

> **2026-12-31 实机验收已执行一轮**（commit 33e36f7 修复 + 全量 776 passed / 1 skipped）。
> 结果：①②③⑤⑥ 自动化 PASS，④ 剩「配 Cookie 后能列出」，⑦ 留本人手动（需真实凭据）。

| # | 项 | 结果 | 备注 |
|---|----|------|------|
| ① | 旧数据升级启动 | ✅ PASS（自动化） | 机器上无真实 r6 数据 → 用 r6 提交（7dfaaa2）代码生成 1.0.6 旧库 + 代表数据，副本启动 2.0.0 实测。**发现并修复**：旧文档无版本行 → 新增启动回填 v1 |
| ② | 断网推飞书 | ✅ PASS | 死代理模拟断网：stage=network，人话「网络错误…请检查网络后重试」，笔记完好 |
| ③ | 飞书错 secret | ✅ PASS | 真连飞书返回 10003 → stage=auth 人话指引；secret 在响应/流水/日志 0 泄漏。**发现并修复**：push 路由从未解析 secret_json |
| ④ | B站私密收藏夹 | ✅ PASS（无 Cookie 路径 + Cookie 路径均已实测） | **发现并修复 2 处**：① B站对无权收藏夹匿名请求现返回 code=0+data=null → 显式判定抛 NEED_LOGIN；② 链接 fid ≠ 列表接口 media_id（media_id = fid×100+12），直查会静默解析成别人同 id 收藏夹（假空清单）→ folder/info 校验式换算（a8f76ce）。实机：导入本人 Cookie 后「AI」收藏夹 101 条真实展开 |
| ⑤ | 批次中途重启 | ✅ PASS（修复后） | **发现并修复 3 处**：resume 不重排 INTERRUPTED / retry_failed 不覆盖 / 同步失败热循环 |
| ⑥ | MCP 客户端 | ✅ PASS | pageboy-mcp.exe 实测：7 工具全列、list_tasks/list_notes/get_note_transcript 正常、后端未启动 → backend_unreachable 人话不崩溃 |
| ⑦ | 3 链接全流程 | ✅ 全链路 PASS（生成 + 飞书推送均实测） | 3 条 B站链接批次 done 3/3，三篇笔记正文 1715/1384/2499 字。**发现并修复 5 处**：① 批次任务无模型参数 → 执行器 resolve_default_model 兜底（76681e0）；② 笔记 SUCCESS 后 ~15s 稳定段错误 → faulthandler 取证定位 chromadb/onnxruntime 与下载器原生 DLL 冲突 → 向量索引改子进程隔离（lcb4b3c/e0753ef）；③ 手动重试批次任务同样缺模型兜底 + 免费模型空内容静默假成功 → run_note_task 入口兜底 + 空笔记守卫（8970397）；④ 飞书 docx 块结构 2 处错误：文本块 key 写成 paragraph（正确为 text，导致所有笔记推送必失败 1770001）、quote/code 类型写反（14/15）→ 按实测修正；⑤ 行内 **加粗** 原样输出 → text_element_style.bold 正确渲染，降级判定收窄为仅表格。真实崩溃-重启-恢复链路实机验证两轮。飞书实测：凭据有效、测试推送 + 真实笔记推送成功，回读文档块结构核对（标题/段落/列表/引用/加粗全部正确） |

### ⑦ 收尾说明（仅剩视觉确认）

1. 推送目标「飞书-验收推送」已配好（folder_token 用应用根目录）；真实笔记已推成功：https://www.feishu.cn/docx/MliEdcV13oBPPxxMVMlcF5lbnMc —— 本人打开核对结构即可；若提示无权限，在飞书里申请权限，或按向导第 4~5 步把应用加为个人文件夹协作者后把 folder_token 换成个人文件夹；
2. 应用根目录里残留几个验收测试文档（「书童推送测试」「块结构实验」），不影响使用，可在飞书「文档 - 应用文件」里删除；
全 PASS 后打 tag `installer-v2.0.0`。

## 发布操作

1. 跑上面 7 条实机注入，全 PASS 后打 tag `installer-v2.0.0` 触发 `windows-installer.yml`；
2. CI 全绿后核对 `SHA256SUMS.txt` 并本地复算（沿用 r6 换血流程）；
3. 首个安装包实测：升级安装不清数据 → 设置页能看到「推送与集成 / 生成预设 / 推送 MCP 模板」。

## 已知边界（如实告知，不是缺陷）

- B站收藏夹接口路径与分页字段按实现时实测口径写了容错读取；首次实机联调若字段变动，改 `playlist_service.py` 一处即可。
- YouTube 私密播放列表 v1 如实标注「暂不支持」（cookies.txt 方案留待验证）。
- 批次执行期间 `-412` 风控会把批次置 paused（设计如此），用户稍后点继续。
- 已知存量问题（非 2.0 引入）：`test_screenshot_policy.py` + `test_universal_gpt_content_format.py` 组合运行的模块桩顺序问题，单文件运行均绿。
