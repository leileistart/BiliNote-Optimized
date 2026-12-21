<div style="display: flex; justify-content: center; align-items: center; gap: 10px;">
    <p align="center">
  <img src="./doc/icon.svg" alt="BiliNote Banner" width="50" height="50"  />
</p>
<h1 align="center" > BiliNote</h1>
</div>

<p align="center"><i>AI 视频笔记生成工具 让 AI 为你的视频做笔记</i></p>

<p align="center">
  <img src="https://img.shields.io/badge/license-MIT-blue.svg" />
  <img src="https://img.shields.io/badge/frontend-react%2019-blue" />
  <img src="https://img.shields.io/badge/backend-fastapi-green" />
  <img src="https://img.shields.io/badge/GPT-openai%20%7C%20deepseek%20%7C%20qwen-ff69b4" />
  <img src="https://img.shields.io/badge/docker-ghcr.io-blue" />
</p>

<p align="center"><sub>当前集成版本 2.5.2（内部测试包，未正式发布）</sub></p>

## ✨ 项目简介

BiliNote 是一个开源的 AI 视频笔记助手。你只需要粘贴一个链接（Bilibili、YouTube、抖音、快手、小红书图文、小宇宙播客，或本地视频文件），它就会自动提取音视频 / 图文内容、转写为文字、再用大模型总结成结构清晰的 Markdown 笔记。

生成的笔记不只是文字——它可以自动插入关键截图、保留跳回原视频的时间戳链接，还能基于笔记内容做 AI 问答（RAG + Function Calling），帮你快速吃透长视频。

## 🎯 核心功能

**多平台支持**
- 视频：哔哩哔哩、YouTube、抖音、快手，以及本地视频文件
- 图文：小红书（最多 9 张图，需在「设置 → 下载配置」填写 Cookie）
- 播客：小宇宙（纯音频，无需 Cookie）
- 浏览器插件（Chrome / Edge / Firefox）一键从当前视频页生成笔记

**智能转写与总结**
- 本地音频转写引擎：Fast-Whisper / MLX-Whisper / Groq / 必剪（BCut），支持 NVIDIA GPU 加速
- 可自由配置 GPT 大模型（OpenAI、DeepSeek、Qwen 等兼容 OpenAI 协议的供应商）
- 自动生成结构化 Markdown 笔记

**笔记富化**
- 可选插入自动截图，图文并茂
- 可选内容跳转链接，点击直接回到原视频对应片段
- 笔记顶部展示视频封面 Banner
- 多模态视频理解：截取关键帧，让 AI「看见」画面内容

**个性化**
- 7 种笔记类型（通用 / 干货文章 / 决策简报 / 教程指南 / 学术 / 会议纪要 / 生活记录）× 3 档深度（精简 / 标准 / 详细）
- 目录、原片跳转、原片截图、AI 总结四类区块可自由开关
- 多版本记录保留，随时回看历史

**AI 问答**
- 基于 RAG 的笔记内容问答，支持半屏 / 全屏模式
- 支持 Function Calling，AI 可主动查询原文数据

**任务管理**
- 全局任务坞 + 任务队列，随时查看进度、取消或重试
- 笔记库支持服务端筛选与标签 / 收藏，阅读页带目录与截图灯箱

## 🧩 当前版本能力

以下为 2.5.2 测试包对应的能力（代码在 `integration/note-style-device` 分支）：

- **笔记类型与深度**：7 种笔记类型 × 3 档深度，类型决定结构骨架、深度决定篇幅（精简 300~600 字 / 标准 800~1800 字 / 详细 2000~4000 字），旧版「风格」参数仍向后兼容
- **任务生命周期**：任务级执行租约（同一任务不会被重复执行）、结果原子落盘（状态变成功时结果一定完整）、中断任务标记与临时文件清理
- **失败卡与重试**：失败按环节给出中文原因与建议；可复用已产出的转写 / 音频继续，也可清空中间产物从头重来
- **工作台**：右下角任务坞、任务队列页、笔记库（服务端筛选 / 标签 / 收藏）、阅读页（目录侧栏 + 截图灯箱）
- **手机投递**：一次性令牌 + 局域网地址 + 浏览器本地生成的二维码，手机扫码即可把链接投到电脑端生成笔记
- **每日 / 每周简报**：按天、按周汇总新笔记生成简报，支持在「设置 → 知识库」配置与导出
- **新平台**：小红书图文（最多 9 图，需在「设置 → 下载配置」填 Cookie）、小宇宙播客（纯音频，无需 Cookie）
- **设备与 GPU**：转写页「设备与性能」自动探测显卡 / 运行库；GPU 加速包当前只提供检测与入口（需手动放置 cuDNN / cuBLAS 运行库），缺库自动回退 CPU，并提供崩溃后的安全模式

> **版本说明**：2.5.2 为内部测试包（tag `installer-v2.5.2`），**未正式发布**，安装包与功能仍在验收中；正式使用请以 master 分支与 Docker 镜像为准。

## 📸 界面预览

![screenshot](./doc/image1.png)
![screenshot](./doc/image3.png)
![screenshot](./doc/image.png)
![screenshot](./doc/image4.png)
![screenshot](./doc/image5.png)

## 🚀 使用指南

### 第一次使用

1. **部署并打开** BiliNote（见下方「部署方式」），浏览器访问 `http://localhost:3015`
2. **配置 AI 模型**：进入「设置 → AI 模型设置 → 添加模型供应商」，填写你的 API Key（如 DeepSeek、OpenAI 等），选择默认模型
3. **配置转写引擎**：进入「设置 → 音频转写配置」，选择本地 Faster Whisper（首次会自动下载模型），或选择在线引擎（Groq / 必剪）

### 生成一篇笔记

1. 在首页输入框粘贴链接（B 站 / YouTube / 抖音 / 快手 / 小红书 / 小宇宙播客），或选择本地视频文件
   - 小红书图文需先在「设置 → 下载配置 → 小红书」填写 Cookie；Cookie 失效时提交会提示并给出跳转入口
   - 小宇宙为纯音频，无需 Cookie；会禁用截图与视频理解选项
2. 按需调整**笔记类型**（通用 / 干货文章 / 决策简报 / 教程指南 / 学术 / 会议纪要 / 生活记录）、**深度**（精简 / 标准 / 详细）以及截图、跳转等选项
3. 点击「生成笔记」
4. 等待进度：解析 → 下载 → 转写 → 总结 → 格式化，完成后自动展示 Markdown 笔记
5. 笔记支持复制、下载 `.md` 文件；带截图的笔记可导出 PDF

### 浏览器插件（可选）

安装插件后，在视频页面点工具栏按钮或悬浮按钮即可一键生成笔记；侧边栏支持 Markdown 预览、思维导图、AI 问答三种视图。

### AI 问答

打开任意一篇已生成的笔记，切换到「AI 问答」标签，直接问「这期视频讲了什么」「第三分钟提到的概念是什么」等，AI 会基于笔记内容（含时间戳）作答。

## 📦 部署方式

### 方式一：Docker 部署（推荐）

```bash
docker pull ghcr.io/leileistart/bilinote-optimized:latest

docker run -d -p 3015:80 \
  -v bilinote-data:/app/backend/data \
  -v bilinote-config:/app/backend/config \
  -v bilinote-static:/app/backend/static \
  -v bilinote-models:/app/backend/models \
  --name bilinote \
  ghcr.io/leileistart/bilinote-optimized:latest
```

四个卷分别持久化：笔记数据库、供应商配置、截图、转写模型缓存。访问 `http://localhost:3015`。

> 镜像由 CI 在推送 `v*` 版本 tag 时构建发布；当前 2.5.2 是内部测试包（tag `installer-v2.5.2`），不会触发镜像构建。拉不到镜像时请用下面的 compose 本地构建，或直接走源码部署。

也可以用仓库里的 compose 起多容器版（前端 / 后端 / nginx 分离，对外端口由 `.env` 的 `APP_PORT` 决定，默认 3015）：

```bash
cp .env.example .env
docker compose up -d --build
```

GPU 加速版（需 NVIDIA 显卡 + Container Toolkit）：

```bash
docker-compose -f docker-compose.gpu.yml up --build -d
```

### 方式二：源码部署

适合本地开发、想改代码或不想用 Docker 的场景。完整步骤（依赖版本、FFmpeg、启动脚本、数据目录）见下方「从源码本地部署」。

## 🛠️ 从源码本地部署

下面按顺序做即可，不需要事先懂 Python / Node 项目结构。全程只需要两个端口：**后端 8483、前端 3015**。

### 0. 准备清单

| 组件 | 版本要求 | 用途 |
| --- | --- | --- |
| Python | **3.11 或更高**（推荐 3.11，依赖按 3.11 验证） | 运行后端 |
| Node.js | **20 或更高**（20 LTS / 22 均可） | 构建并运行前端 |
| pnpm | **9.x 或更高**（`npm install -g pnpm`） | 安装前端依赖（也可回退用 npm） |
| FFmpeg | 任意较新版本，**必须装** | 抽取音频、视频截图 |
| Git | 任意版本 | 拉取代码 |

> 后端依赖较重（faster-whisper、ctranslate2、chromadb、sentence-transformers、yt-dlp 等），首次安装需要预留几百 MB 磁盘和较长时间；网络慢可在 pip 命令后加 `-i https://pypi.tuna.tsinghua.edu.cn/simple`。

### 1. 拉取代码

```bash
git clone https://github.com/leileistart/BiliNote-Optimized.git
cd BiliNote-Optimized
```

默认拿到 master 分支。若要跑 2.5.2 测试包对应的代码（集成分支）：

```bash
git fetch origin integration/note-style-device
git checkout integration/note-style-device
```

### 2. 安装后端依赖（Python）

Windows（PowerShell / CMD）：

```powershell
cd backend
python -m venv venv
venv\Scripts\activate
python -m pip install -U pip
python -m pip install -r requirements.txt
```

macOS / Linux：

```bash
cd backend
python3 -m venv venv
source venv/bin/activate
python -m pip install -U pip
python -m pip install -r requirements.txt
```

虚拟环境目录固定建议放在 `backend/venv`（或 `backend/.venv`），启动脚本会自动识别；用 conda 也可以，启动脚本会读取当前激活的 conda 环境。

### 3. 安装前端依赖（Node.js）

```bash
cd BillNote_frontend
pnpm install
```

没装 pnpm 就先 `npm install -g pnpm`；实在不想装 pnpm，也可以用 `npm install` + `npm run dev`，但仓库锁文件是 `pnpm-lock.yaml`，优先 pnpm。

### 4. 安装 FFmpeg

- **Windows**：到 [gyan.dev builds](https://www.gyan.dev/ffmpeg/builds/) 下载解压，把 `bin` 目录路径填到 `backend/.env` 的 `FFMPEG_BIN_PATH`（写目录或 `ffmpeg.exe` 全路径都行），不必改系统 PATH
- **macOS**：`brew install ffmpeg`
- **Ubuntu / Debian**：`sudo apt install ffmpeg`

装完在命令行执行 `ffmpeg -version` 能输出版本号即可。

### 5. 启动（推荐一键脚本：`scripts/launch_bilinote.py`）

仓库自带启动入口 `scripts/launch_bilinote.py`，它会依次检查 Python / 虚拟环境、前端依赖、Node / 包管理器、FFmpeg 和端口占用，然后同时拉起后端与前端，并把日志写到 `logs/`：

```bash
python scripts/launch_bilinote.py
```

Windows 用户也可以直接双击仓库根目录的 `启动BiliNote.bat`（或 `启动BiliNote.ps1`、`run.bat`），它们调用的就是同一个脚本。

常用参数：

```bash
python scripts/launch_bilinote.py --check                 # 只做前置检查，不启动服务
python scripts/launch_bilinote.py --no-browser            # 启动后不自动打开浏览器
python scripts/launch_bilinote.py --python backend/venv/bin/python   # 指定解释器
```

启动完成后：

- 前端页面：<http://localhost:3015>
- 后端健康检查：<http://localhost:8483/api/sys_check>

首次启动会自动创建 `backend/bili_note.db`、`backend/static/`、`backend/uploads/`、`backend/note_results/` 等目录，不需要手动建库。

**不想用脚本**就开两个终端手动启动（作用与脚本一致）：

```bash
# 终端 A：后端（必须先 cd 到 backend，数据库和输出目录都按当前目录生成）
cd backend && python main.py        # 监听 8483

# 终端 B：前端
cd BillNote_frontend && pnpm dev    # 监听 3015，/api 与 /static 自动代理到 8483
```

**改端口**：在项目根目录复制一份 `.env`（`cp .env.example .env`），改 `BACKEND_PORT`（默认 8483）和 `VITE_FRONTEND_PORT`（默认 3015）；前端代理目标由 `VITE_API_BASE_URL`（默认 `http://127.0.0.1:8483`）决定。启动脚本与后端都会读取 `backend/.env` 和根目录 `.env`。

### 6. 配置模型 Key（写进本地 SQLite，不要放环境变量）

1. 打开 <http://localhost:3015>，进入「设置 → AI 模型设置 → 添加模型供应商」
2. 填 Base URL、API Key、模型名，勾选启用，回到首页选好模型即可生成笔记
3. 转写引擎在「设置 → 音频转写配置」：选本地 Faster-Whisper（首次会自动下载模型）或 Groq / 必剪等在线引擎

> **API Key 只存在本地 SQLite 数据库 `backend/bili_note.db` 里**（由页面写入），不要写进 `.env`、不要提交到 Git、也不要用环境变量注入。Docker 部署同理，容器起来后在页面里填。

### 7. 数据与笔记结果落在哪

默认都在 `backend/` 工作目录下：

| 路径 | 内容 |
| --- | --- |
| `backend/bili_note.db` | SQLite 数据库：笔记、任务记录、模型供应商与 Key |
| `backend/config/*.json` | 运行时配置：转写器、代理、各平台下载 Cookie、本地模型目录等 |
| `backend/static/screenshots/<task_id>/` | 笔记截图，前端通过 `/static/screenshots/...` 访问 |
| `backend/uploads/` | 上传的本地视频文件 |
| `backend/note_results/` | 任务中间产物：转写缓存、Markdown 草稿、`*.status.json` |
| `backend/models/whisper/` | 本地 Whisper 模型缓存（可用 `WHISPER_MODEL_DIR` 指向别处） |

备份/迁移时把整个 `backend/` 下的这几项带走即可；删掉 `bili_note.db` 等于清空配置与历史笔记。

### 8. 浏览器插件与 Tauri 桌面壳（可选，单独构建）

**浏览器插件**（Vue 3 + MV3，见 `BillNote_extension/`）：

```bash
cd BillNote_extension
pnpm install
pnpm build          # 产物在 BillNote_extension/extension/
```

Chrome / Edge：`chrome://extensions/` → 打开「开发者模式」→「加载已解压的扩展程序」→ 选 `BillNote_extension/extension/`；Firefox 用 `about:debugging` 临时载入同目录的 `manifest.json`。插件首次使用需在设置页填后端地址（默认 `http://127.0.0.1:8483`），并复用后端已配置好的供应商。开发模式用 `pnpm dev`（watch 输出到 `extension/`）。

**Tauri 桌面壳**（`BillNote_frontend/src-tauri/`，需要 Rust 工具链和系统 WebView）。桌面端把后端打成 sidecar，先构建后端可执行文件：

```bash
# macOS / Linux
bash backend/build.sh

# Windows
backend\build.bat
```

产物会落到 `BillNote_frontend/src-tauri/bin/BiliNoteBackend/`，然后再构建桌面壳：

```bash
cd BillNote_frontend
pnpm install
pnpm exec tauri dev      # 开发：复用 3015 前端与 8483 后端
pnpm exec tauri build    # 打安装包（安装包为 2.5.x 内部测试产物，未正式发布）
```

### 9. 常见问题

- **提示端口被占用**：8483（后端）或 3015（前端）被别的程序占了。启动脚本会给出 `netstat` / `lsof` 命令；也可以按上面第 5 步改端口。
- **首次生成笔记很慢**：本地 Faster-Whisper 模型需要下载（百 MB 到 1 GB+），下完后续任务会快很多；也可先在「音频转写配置」里换更小的模型。
- **前端起来了但页面提示连不上后端**：确认后端确实在 `backend/` 目录下启动（`python main.py`），并且 8483 没有被防火墙拦截。

## ⚙️ 依赖说明

**FFmpeg**：音频提取与转码必需。Docker 部署已内置；源码部署需自行安装（Windows 下载后把 `bin` 目录填入 `backend/.env` 的 `FFMPEG_BIN_PATH`，免改系统 PATH；Mac `brew install ffmpeg`；Ubuntu `sudo apt install ffmpeg`）。一键启动脚本会自动把该目录加入子进程 PATH。

**GPU 加速（可选）**：本地 Faster-Whisper 转写支持 NVIDIA GPU。后端会自动探测 CUDA 与 cuDNN / cuBLAS，可用则走 GPU、否则回退 CPU；GPU 加速包当前只提供检测与入口（运行库需手动放置），原生崩溃后会自动进入 CPU 安全模式，不会把服务带崩。

## 📜 License

MIT License

---

欢迎提交 PR、提 issue，一起完善 BiliNote。
