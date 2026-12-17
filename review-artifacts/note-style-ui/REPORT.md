# BiliNote 前端界面结构核实报告

- 基线：`origin/integration/note-style-device`，head `8cfd150`（merge: 合入 feat/library-server-filter）
- 方式：在 `/tmp` 下用独立 `git worktree` 检出该 commit，启动 Vite dev server（3015）实际渲染；仓库工作区未改动
- 后端：未启动真实后端，使用最小只读 mock（8483，仅 `sys_check` / `sys_health` / `system_capabilities` / `transcriber_config` / `tasks` / `documents` / `knowledge` 等首屏接口，返回固定样例数据）
- 截图目录：`/workspace/BiliNote-Optimized-83xe5qpn/review-artifacts/note-style-ui/`
- 渲染尺寸：桌面 1440×900，平板 760×900，移动端 390×844（DPR=2）

---

## 1. 现在有几套主要界面

**结论：两套业务主界面 + 一套全局设置壳 + 两个独立页。**

| 界面 | 路由 | 页面组件 | 布局组件 | 页面标题 |
| --- | --- | --- | --- | --- |
| 经典页面 / 生成页 | `/`（index） | `BillNote_frontend/src/pages/HomePage/Home.tsx` | `src/layouts/HomeLayout.tsx`（左表单 / 中历史 / 右预览三栏） | 无页面标题 |
| 工作台 | `/inbox`、`/queue`、`/library`、`/library/:id` | `pages/Workbench/Inbox.tsx`、`Queue.tsx`、`Library.tsx`、`DocumentDetail.tsx` | `src/layouts/WorkbenchLayout.tsx`（左固定侧栏 + 顶栏 + 内容区） | 工作台 / 处理队列 / 笔记库 / 笔记标题 |
| 设置（全局壳） | `/settings/*` | `pages/SettingPage/index.tsx` + `Menu.tsx` | `src/layouts/SettingLayout.tsx`（300px 左菜单 + 右内容） | 设置 |
| 每日简报 | `/briefing` | `pages/BriefingPage/index.tsx` | 无工作台外壳（自带顶栏） | 每日简报 |
| 首启引导 | `/onboarding` | `pages/Onboarding/index.tsx` | 无外壳 | 欢迎使用 BiliNote |
| 404 | `*` | `pages/NotFoundPage/index.tsx` | 无外壳 | 你好像走丢了哦！～～ |

路由定义见 `src/App.tsx:85-115`：

- `/onboarding`、`/briefing` 是 `/` 路由之外的独立页；
- `/` 的 index 是经典生成页；
- `/inbox`、`/queue`、`/library`、`/library/:id` 包在 `WorkbenchLayout` 里；
- `/settings` 与工作台平级，**不在** `WorkbenchLayout` 内（进入设置后工作台侧栏消失）。

### 导航入口

经典生成页（桌面，`HomeLayout.tsx:184-221`）：

- 左栏顶部：BiliNote logo、主题切换、`收起工作区`（PanelLeftClose）、`全局配置`（SlidersHorizontal 齿轮，`aria-label="打开全局配置"`）；
- 中间栏顶部：`生成历史` + 收起按钮；
- **没有**“工作台”入口。

工作台（`WorkbenchLayout.tsx`）：

- 桌面 ≥768px：左侧 `w-56`（224px）固定侧栏，依次为 `工作台`(/inbox)、`处理队列`(/queue)、`笔记库`(/library)、`设置`(/settings)（`WorkbenchLayout.tsx:42-57`）；下方是灰色不可点的 `即将上线：标签 / 合集 / 跨笔记问答`；侧栏最底部是 `经典生成页`(/ )；
- 顶栏右侧：`生成页`按钮（Sparkles 图标，`sm:flex`，<640px 隐藏）、主题切换、齿轮设置（`WorkbenchLayout.tsx:152-161`）；
- 移动端 <768px：侧栏隐藏，改为顶栏下方的横向导航，只有上述 4 项，**没有**“经典生成页”（`WorkbenchLayout.tsx:176-194`）。

---

## 2. 默认落点

**浏览器访问根地址：经典生成页（`/`）。桌面壳同一路由也是经典生成页，但首次启动例外。**

- Web：`BrowserRouter`，`http://host:3015/` → `/` → `HomePage`（`App.tsx:73-75`、`85-115`）；
- 桌面：Tauri 窗口加载 `frontendDist` 根路径（`src-tauri/tauri.conf.json:8` 仅配了 devUrl，未指定具体页面），因为检测到 `__TAURI_INTERNALS__` 会改用 `HashRouter`，根仍是 `#/` → 经典生成页；
- 首次启动：`OnboardingGuard` 检测 `localStorage['bilinote-onboarded'] !== '1'`，强制跳 `/onboarding`（`App.tsx:24-32`）；引导结束 `navigate('/inbox')`（`Onboarding.tsx:199-202`），按钮文案为“跳过/完成，进入收件箱”（`Onboarding.tsx:376-385`）。所以**桌面首启落在工作台，之后每次启动落在经典生成页**；
- Web 端不触发该守卫，`/onboarding` 只能手动改 URL 进入。

实测：

- 模拟 Tauri 首启：`http://127.0.0.1:3015/#/onboarding`，标题“欢迎使用 BiliNote”；
- 写入 `bilinote-onboarded=1` 后：`http://127.0.0.1:3015/`，经典生成页。

---

## 3. 两套界面具体怎么切换

**只有链接/按钮，没有菜单、没有快捷键（代码中未发现全局快捷键），也没有常驻的“工作台”入口在生成页上。**

| 方向 | 入口 | 界面上的准确位置 | 生效宽度 | 落点 |
| --- | --- | --- | --- | --- |
| 工作台 → 经典 | `经典生成页` 链接（Sparkles + ↗） | 左侧栏**最底部**，分隔线下方，12px 小字 | ≥768px | `/` |
| 工作台 → 经典 | `生成页` 按钮（Sparkles） | 顶栏右侧、主题切换左边，幽灵按钮 | ≥640px | `/` |
| 工作台 → 经典 | 设置页右上角 `返回首页` 图标（SlidersHorizontal，仅 hover 提示） | 设置页 300px 左栏 header 右侧 | 任意宽度 | `/`（不是回工作台） |
| 经典 → 工作台 | **无常驻入口**；仅右下角任务坞（TaskDock） | 右下角悬浮胶囊 `N 个任务进行中 / 刚完成 N 条` → 展开 → 每条任务的 `查看进度` / `查看笔记` | 任意宽度，但有任务时才出现 | 服务端任务 → `/queue` 或 `/library/:id`；本地任务 → `/`（仍是经典页） |
| 经典 → 工作台 | 直接改 URL `/inbox`、`/queue`、`/library` | — | — | 对应工作台页 |
| 工作台 → 简报 | `每日简报` 卡片 | 工作台首页最底部“知识库 / 简报”两卡之一 | 任意宽度 | `/briefing` |
| 设置 → 简报 | `查看今日简报` 按钮 | 设置 → 知识库，顶部“每日简报”卡片右侧 | 任意宽度 | `/briefing` |
| 简报 → 设置 | 左上角返回箭头 | 简报页顶栏左侧 | 任意宽度 | `/settings/knowledge` |
| 工作台 → 设置 | 侧栏 `设置` / 顶栏齿轮 | 左栏第 4 项 / 顶栏最右 | 任意宽度 | `/settings/model` |

实测点击结果：

- 工作台侧栏“经典生成页” → `/`；顶栏“生成页” → `/`；
- 生成页任务坞“查看进度”（服务端种子任务）→ `/queue`；
- 390px 工作台：顶栏“生成页”按钮 `display:none`（实测 0×0），侧栏也不存在；唯一回经典页的可见路径是 **设置 → 右上角 `返回首页` 图标**（两步，图标无文字）。

> 任务坞本身是全局的：它渲染在 `Routes` 之外（`App.tsx:117-119`），经典页、工作台、简报、甚至 onboarding 上都会出现；无任务时返回 `null`（`TaskDock.tsx:342`），所以不能当作稳定导航。

---

## 4. 工作台内部子页面

| 子页面 | 路由 | 入口 | 说明 |
| --- | --- | --- | --- |
| 工作台（收件箱） | `/inbox` | 侧栏/横向导航第 1 项；onboarding 完成；笔记库空态“去工作台开始” | 页面标题“工作台”，内容是提交表单 + 进行中 + 需处理 + 最近生成 + 知识库/简报卡片 |
| 处理队列 | `/queue` | 导航第 2 项（带进行中数量徽标）；工作台“全部队列”；失败卡“查看失败卡与日志”；任务坞“查看进度” | 排队中 / 进行中 / 最近完成三列，可详情、取消、重试 |
| 笔记库 | `/library` | 导航第 3 项（带笔记数徽标）；工作台“打开笔记库”/最近生成；队列“笔记” | 服务端筛选、搜索、排序、分页、卡片/列表、收藏、删除 |
| 笔记详情 | `/library/:id` | 笔记库卡片/行；队列“笔记”；工作台最近生成；任务坞“查看笔记” | 无导航项，导航仍高亮“笔记库”；顶部返回按钮“笔记库” |
| 设置 | `/settings/*` | 导航第 4 项 / 顶栏齿轮 / 生成页齿轮 | 工作台外壳在此消失，回到全局设置壳 |
| 每日简报 | `/briefing` | 工作台底部“每日简报”卡；设置→知识库“查看今日简报” | **不在工作台外壳内**，无工作台侧栏/横向导航；返回指向 `/settings/knowledge` |
| 标签 / 合集 / 跨笔记问答 | 无路由 | 侧栏“即将上线”区 | `cursor-not-allowed`，不可点击 |

注意：`/briefing` 虽然在产品语义上属于工作台，但代码里是 `App.tsx:86` 的独立路由，不在 `WorkbenchLayout` 的 `<Outlet />` 内。

---

## 5. 功能重叠与分工

### 两边都能做（重叠）

- 提交视频链接 / 上传本地视频（生成页 `NoteForm`；工作台 `Inbox` 的“粘贴链接 / 上传视频”）；
- 查看任务进度：生成页有进度卡与阶段，工作台有收件箱“进行中”和队列三列，另有全局任务坞；
- 打开笔记阅读：笔记库详情复用生成页的 `MarkdownViewer`，因此思维导图、转写稿、AI 问答、复制/导出 Markdown、加入知识库在详情页也能用；
- 失败重试、主题切换、进入设置、加入知识库。

### 只能在生成页做

- 完整生成参数：模型、7 种笔记类型、3 档深度、格式、视频理解/采样间隔/拼图尺寸/备注等高级选项（`NoteForm.tsx`）；
- 生成过程实时流式文字（SSE，`useTaskPolling.ts:50-100`）、生成中阶段进度卡、完成条 `NoteCompletionBar`（`MarkdownViewer.tsx:352-353` 只在无外部 `task` 时出现）；
- 生成历史（本地 `taskStore`，含搜索/筛选/删除/重试）；
- 失败时的完整失败卡/日志（`TaskProgress`）。

### 只能在工作台做

- 笔记库的服务端筛选/搜索/排序/分页、收藏、删除（`Library.tsx`，`?keyword=` 等查询参数）；
- 处理队列的取消/重试/详情（`Queue.tsx`）；
- 每日简报页（手动重试生成、在 Obsidian 打开）；
- 工作台的全局搜索框（顶栏，回车跳 `/library?keyword=`）。

### 一个已实测的数据割裂

同一时刻，工作台队列有 4 条任务（排队 1、进行中 1、失败 1、成功 1），笔记库 5 篇；生成页中间“生成历史”显示 **0 条**，但右下角任务坞显示 2 个进行中。原因是生成页历史只读本地 `taskStore`（`NoteHistory.tsx:5`），队列/笔记库读 `workspaceStore` 的服务端数据；两边只通过任务坞和工作台合并展示部分重叠。

### 提交能力差异

工作台收件箱固定提交 `quality: medium`、`note_style_type: 'general'`、`note_depth: 'brief'`、`format: ['toc','summary']`（`store/workspaceStore/index.ts:344-361`），页面上也写明“默认用全局默认模型和精简深度”（`Inbox.tsx:172`）；生成页可改这些参数。两边都能“开始生成”，但产物类型/深度不同。

---

## 6. 移动端 390px 导航

### 工作台

- 顶栏：logo + 搜索框 + 主题 + 设置齿轮；**没有**“生成页”按钮（`hidden ... sm:flex`，实测 `display:none`）；
- 顶栏下方：横向单行导航（`md:hidden`，`overflow-x-auto`），4 项：工作台 / 处理队列 / 笔记库 / 设置；
- 实测 390px：导航 `clientWidth = scrollWidth = 390`，4 项 x 坐标约 8 / 94 / 192 / 278，**全部放得下**，无需滚动；更窄时才会横向滚动；
- **没有汉堡菜单/抽屉**，所以不存在“导航展开/收起”状态。

### 经典生成页

- 顶栏：logo + 主题 + 设置齿轮，无任何工作台入口；
- 顶栏下方是页内视图切换：`生成 / 笔记 / 历史`（`HomeLayout.tsx:97-147`），这是同一页的三个面板，不是路由导航；
- 任务坞在右下角以圆形角标出现，展开后覆盖表单大半区域。

### 能否互相到达

- 工作台 → 经典：可通过“设置 → 右上角 `返回首页` 图标”两步到达；也可用浏览器返回键/改 URL；
- 经典 → 工作台：**没有可见入口**（390px 实测页面唯一天然链接是 `/settings`）；只有任务坞在有服务端任务时能把人带到 `/queue`；
- 640–767px 之间：工作台顶栏“生成页”按钮可见，但侧栏仍隐藏（760px 截图可见）；
- ≥768px：侧栏底部“经典生成页”+ 顶栏“生成页”两个入口都在。

补充事实：设置页在 390px 下仍是固定 300px 左菜单，右侧内容区只剩约 90px 且外层 `overflow-hidden`（`SettingLayout.tsx:21-24`），内容被裁切，无法横向滚动查看。

---

## 7. 观察到的事实问题（只列事实）

1. **生成页没有任何常驻的“工作台”入口。** 桌面/移动端都只有设置齿轮；代码中生成页的 `<Link>` 仅 `/settings`（`HomeLayout.tsx:114-119`、`212`）。
2. **移动端工作台没有“生成页”入口。** 顶栏按钮 `<640px` 隐藏（`WorkbenchLayout.tsx:156`），侧栏 `<768px` 隐藏（`:76`），横向导航里也没有“经典生成页”；唯一路径是设置页的图标按钮（无文字，仅 hover tooltip“返回首页”，`SettingLayout.tsx:37-45`）。
3. **同一入口在不同宽度下名称/存在性不同。** “经典生成页”（侧栏）、“生成页”（顶栏）、“生成”（移动端顶栏/view tab）三种叫法；页面本身没有标题。
4. **“工作台”同时指外壳和 `/inbox` 单页。** 侧栏“工作台”进入的是提交表单页（标题“工作台”，URL `/inbox`）；引导页文案却叫“收件箱”（`Onboarding.tsx:380-383`）。
5. **简报页游离在工作台之外。** `/briefing` 无工作台导航，页面标题“每日简报”，左上返回固定去 `/settings/knowledge`（`BriefingPage/index.tsx:150-154`），从工作台进入后按返回会离开工作台。
6. **简报入口较深且分散。** 工作台首页最底部两张卡（需滚过提交、进行中、需处理、最近生成）；另一个入口在 设置 → 知识库卡片右上“查看今日简报”（`Knowledge.tsx:253-268`）。两个导航栏都没有“简报”。
7. **设置页吞掉工作台导航，且“返回首页”回的是经典页。** 工作台点“设置”后侧栏变成设置菜单，返回图标落 `/`，不是回工作台；简报的返回也落在设置。
8. **任务坞是唯一跨界面通道，但落点不稳定。** 同一个“查看进度”：本地任务 → `/`（经典页），服务端任务 → `/queue`，成功且有文档 → `/library/:id`（`TaskDock.tsx:292-308`）；无任务时任务坞不渲染（`:342`）。
9. **任务坞在 390px 展开后遮挡内容。** 固定右下角、最大宽 20rem（`TaskDock.tsx:346-347`），实测展开面板覆盖表单大半，且没有遮罩/关闭按钮（只有右上角 chevron）。
10. **生成页历史与工作台队列不同源。** 实测生成页历史 0 条、工作台队列 4 条、任务坞 2 条并排出现（截图 01/03/21），用户会看到三套计数。
11. **设置页移动端不可用。** 390px 下 300px 固定菜单 + 被裁切的右栏（截图 17），无法横向滚动。
12. **“即将上线”三项占据主导航位置但不可点。** 标签/合集/跨笔记问答以低透明度、`cursor-not-allowed` 呈现（`WorkbenchLayout.tsx:97-113`）。
13. **404 只提供“返回首页”**（→ 经典页，`NotFoundPage/index.tsx:12-16`），从工作台输错 URL 会被送回经典页。
14. **桌面首启与后续启动落点不同。** 首启 onboarding → `/inbox`；之后启动 → `/` 经典页（见第 2 节）。

---

## 8. 截图

| 截图 | 内容 |
| --- | --- |
| [01 桌面经典生成页](computer:///workspace/BiliNote-Optimized-83xe5qpn/review-artifacts/note-style-ui/01-desktop-classic-home.png) | 三栏布局；左栏顶部只有主题/收起/设置；中栏“生成历史 0 条”；右下任务坞 |
| [02 桌面工作台首页](computer:///workspace/BiliNote-Optimized-83xe5qpn/review-artifacts/note-style-ui/02-desktop-workbench-inbox.png) | 左侧导航四项 + 即将上线 + 底部“经典生成页”；顶栏“生成页” |
| [03 处理队列](computer:///workspace/BiliNote-Optimized-83xe5qpn/review-artifacts/note-style-ui/03-desktop-workbench-queue.png) | 排队/进行中/最近完成三列 |
| [04 笔记库](computer:///workspace/BiliNote-Optimized-83xe5qpn/review-artifacts/note-style-ui/04-desktop-workbench-library.png) | 服务端筛选、卡片/列表、收藏/删除 |
| [05 每日简报](computer:///workspace/BiliNote-Optimized-83xe5qpn/review-artifacts/note-style-ui/05-desktop-briefing.png) | 独立页，无工作台导航，返回箭头指向设置 |
| [06 设置→知识库](computer:///workspace/BiliNote-Optimized-83xe5qpn/review-artifacts/note-style-ui/06-desktop-settings-knowledge.png) | 设置壳；右上“返回首页”图标；“查看今日简报”入口 |
| [07 任务坞展开（工作台）](computer:///workspace/BiliNote-Optimized-83xe5qpn/review-artifacts/note-style-ui/07-desktop-taskdock-expanded.png) | 右下悬浮，覆盖内容 |
| [08 生成页左栏收起](computer:///workspace/BiliNote-Optimized-83xe5qpn/review-artifacts/note-style-ui/08-desktop-classic-left-collapsed.png) | 左侧仅剩 32px 展开条（PanelLeftOpen） |
| [09 760px 工作台](computer:///workspace/BiliNote-Optimized-83xe5qpn/review-artifacts/note-style-ui/09-tablet-760-workbench-inbox.png) | 侧栏消失、横向导航出现、顶栏“生成页”仍在 |
| [10 390px 生成页](computer:///workspace/BiliNote-Optimized-83xe5qpn/review-artifacts/note-style-ui/10-mobile-390-classic-home.png) | 顶栏只有主题/设置；生成/笔记/历史视图切换；无工作台入口 |
| [11 390px 工作台](computer:///workspace/BiliNote-Optimized-83xe5qpn/review-artifacts/note-style-ui/11-mobile-390-workbench-inbox.png) | 横向四项导航，无“生成页”按钮 |
| [12 390px 队列](computer:///workspace/BiliNote-Optimized-83xe5qpn/review-artifacts/note-style-ui/12-mobile-390-workbench-queue.png) | 单列任务卡 |
| [13 390px 笔记库](computer:///workspace/BiliNote-Optimized-83xe5qpn/review-artifacts/note-style-ui/13-mobile-390-workbench-library.png) | 筛选栏与卡片 |
| [14 390px 简报](computer:///workspace/BiliNote-Optimized-83xe5qpn/review-artifacts/note-style-ui/14-mobile-390-briefing.png) | 独立页，左上返回设置 |
| [15 390px 设置](computer:///workspace/BiliNote-Optimized-83xe5qpn/review-artifacts/note-style-ui/15-mobile-390-classic-settings.png) | 设置默认跳 `/settings/model` |
| [16 任务坞“查看进度”落点](computer:///workspace/BiliNote-Optimized-83xe5qpn/review-artifacts/note-style-ui/16-desktop-dock-click-lands-queue.png) | 从生成页任务坞点击后落到 `/queue` |
| [17 390px 设置被裁切](computer:///workspace/BiliNote-Optimized-83xe5qpn/review-artifacts/note-style-ui/17-mobile-390-settings-clipped.png) | 300px 固定菜单，右侧内容越界 |
| [18 桌面首启引导](computer:///workspace/BiliNote-Optimized-83xe5qpn/review-artifacts/note-style-ui/18-desktop-tauri-first-run-onboarding.png) | 模拟 Tauri 首启 → `#/onboarding` |
| [19 桌面已完成引导](computer:///workspace/BiliNote-Optimized-83xe5qpn/review-artifacts/note-style-ui/19-desktop-tauri-onboarded-classic.png) | 之后启动 → `/` 经典页 |
| [20 404](computer:///workspace/BiliNote-Optimized-83xe5qpn/review-artifacts/note-style-ui/20-desktop-404.png) | 只有“返回首页” |
| [21 生成页任务坞展开](computer:///workspace/BiliNote-Optimized-83xe5qpn/review-artifacts/note-style-ui/21-desktop-classic-taskdock-open.png) | 生成页上唯一的跨界面入口 |
| [22 390px 生成页任务坞展开](computer:///workspace/BiliNote-Optimized-83xe5qpn/review-artifacts/note-style-ui/22-mobile-390-classic-taskdock-open.png) | 面板遮挡表单 |
| [23 笔记详情](computer:///workspace/BiliNote-Optimized-83xe5qpn/review-artifacts/note-style-ui/23-desktop-library-detail.png) | 复用阅读器；顶部“← 笔记库”；导航仍高亮笔记库 |

机器可读探测结果：`ui-probe.json`（每页可见链接/按钮、标题、导航尺寸）、`flow-probe.json`（点击跳转结果、Tauri 守卫行为）。

关于“导航展开状态”：工作台没有可展开的导航（无汉堡/抽屉），因此没有对应截图；上述 07/21/22 是唯一可展开的全局任务坞，08 是生成页左栏的收起/展开。

---

## 9. 边界与未覆盖

- 未启动真实后端，也没有真实下载/转写/LLM 调用；任务、笔记、简报、能力探测均为 mock 固定数据，只用于让页面可渲染。因此截图中的计数、标题、封面占位（平台名）不代表真实数据，封面图未加载真实图片。
- 桌面壳未真正启动 Tauri，只通过注入 `__TAURI_INTERNALS__` 在 Chrome 中复现 `HashRouter` + `OnboardingGuard` 行为；未验证原生窗口、托盘、sidecar 启动。
- 未验证登录/OAuth、手机投递二维码、Obsidian 实际打开等依赖外部环境的链路。
- 仅核对 `8cfd150`；其他分支/后续提交可能不同。
