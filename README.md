<div style="display: flex; justify-content: center; align-items: center; gap: 10px;">
    <p align="center">
  <img src="./doc/icon.svg" alt="Pageboy Banner" width="50" height="50"  />
</p>
<h1 align="center" > 书童 Pageboy</h1>
</div>

<p align="center"><i>AI 视频笔记生成工具 让 AI 为你的视频做笔记</i></p>

<p align="center">
  <img src="https://img.shields.io/badge/license-MIT-blue.svg" />
  <img src="https://img.shields.io/badge/frontend-react%2019-blue" />
  <img src="https://img.shields.io/badge/backend-fastapi-green" />
  <img src="https://img.shields.io/badge/GPT-openai%20%7C%20deepseek%20%7C%20qwen-ff69b4" />
  <img src="https://img.shields.io/badge/docker-ghcr.io-blue" />
</p>

**书童（Pageboy）** 是一个可本地部署的内容加工工具：把 B 站、YouTube、抖音、快手链接、播客与本地音视频，读成两份文本——一份结构化笔记，一份去口水的书面原文，互链导出 Obsidian。

> **v1.0.5 新增**：两级串行双产物链路落地——原始转写只进模型一遍，先保守清洗出书面原文、再基于书面原文生成总结笔记，两份都保存；提示词改为薄规则 + 结构自适应，界面只留「简略 / 完整」，不再让用户选内容类型。另修复五类真实样本自测发现的保留率误判与对话说话人标签问题，后端全量测试 636 项全绿。

本项目是 [BiliNote](https://github.com/JefferyHcool/BiliNote)（MIT，Copyright (c) 2024 Jeffery Huang）的独立衍生发行版，基线与增量见 `NOTICE`；**非官方版本，与原作者无隶属、合作或背书关系**。书童只保证一件事：结论有出处，原话能点回去。

## ✨ 项目简介

书童 Pageboy 是一个开源的 AI 视频笔记助手。你只需要粘贴一个链接（Bilibili、YouTube、抖音、快手、小红书图文、小宇宙播客，或本地视频文件），它就会自动提取音视频 / 图文内容、转写为文字、再用大模型总结成结构清晰的 Markdown 笔记。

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
- 多种笔记格式（摘要 / 思维导图 / 详细大纲等）
- 多种总结风格（学术风、口语风、重点提取等）
- 多版本记录保留，随时回看历史

**AI 问答**
- 基于 RAG 的笔记内容问答，支持半屏 / 全屏模式
- 支持 Function Calling，AI 可主动查询原文数据

**任务管理**
- 生成历史面板，支持折叠 / 展开
- 搜索笔记标题，快速定位

## 📸 界面预览

![生成页](./doc/screenshots/01-generate.png)
![阅读页](./doc/screenshots/02-reading.png)
![笔记库](./doc/screenshots/03-library.png)
![夜读模式](./doc/screenshots/04-generate-dark.png)
![笔记与原文对照](./doc/screenshots/05-compare.png)

## 🚀 使用指南

### 第一次使用

1. **部署并打开** 书童（见下方「部署方式」），浏览器访问 `http://localhost:3015`
2. **配置 AI 模型**：进入「设置 → 模型供应商」，填写你的 API Key（如 DeepSeek、OpenAI 等），选择默认识别模型
3. **配置转写引擎**：进入「设置 → 音频转写配置」，选择本地 Faster Whisper（首次会自动下载模型），或选择在线引擎（Groq / 必剪）

### 生成一篇笔记

1. 在首页输入框粘贴链接（B 站 / YouTube / 抖音 / 快手 / 小红书 / 小宇宙播客），或选择本地视频文件
   - 小红书图文需先在「设置 → 下载配置 → 小红书」填写 Cookie；Cookie 失效时提交会提示并给出跳转入口
   - 小宇宙为纯音频，无需 Cookie；会禁用截图与视频理解选项
2. 按需调整**笔记格式**、**总结风格**等选项
3. 点击「生成笔记」
4. 等待进度：解析 → 下载 → 转写 → 总结 → 格式化，完成后自动展示 Markdown 笔记
5. 笔记支持复制、下载 `.md` 文件；带截图的笔记可导出 PDF

### 浏览器插件（可选）

安装插件后，在视频页面点工具栏按钮或悬浮按钮即可一键生成笔记；侧边栏支持 Markdown 预览、思维导图、AI 问答三种视图。

### AI 问答

打开任意一篇已生成的笔记，切换到「AI 问答」标签，直接问「这期视频讲了什么」「第三分钟提到的概念是什么」等，AI 会基于笔记内容（含时间戳）作答。

## 📦 部署方式

### 方式一：Windows 安装包（推荐普通用户）

到 [GitHub Releases](https://github.com/leileistart/BiliNote-Optimized/releases/latest) 下载 `Pageboy_<版本>_x64-setup.exe`，双击安装即可，无需安装 Python、Node.js、FFmpeg 或 CUDA。

**1.0.4 起安装包默认内置 FFmpeg 与 CUDA 运行库（cuDNN / cuBLAS / CUDA Runtime）**：有 NVIDIA 显卡且驱动较新（≥ 527.41）时自动启用 GPU 加速；没有独立显卡或驱动过旧时自动回退 CPU，生成笔记照常可用。首次生成笔记需联网下载一次 Whisper 转写模型，并在设置中填写一个 AI 模型 API Key。

### 方式二：Docker 部署

```bash
docker pull ghcr.io/<your-org>/pageboy:latest

docker run -d -p 3015:80 \
  -v pageboy-data:/app/backend/data \
  -v pageboy-config:/app/backend/config \
  -v pageboy-static:/app/backend/static \
  -v pageboy-models:/app/backend/models \
  --name pageboy \
  ghcr.io/<your-org>/pageboy:latest
```

> 待填：`<your-org>` 需在 CI 推送镜像后替换为实际组织名；卷名与容器名已随品牌改名为 `pageboy-*`，既有部署升级时请先按旧名备份数据卷。

四个卷分别持久化：笔记数据库、供应商配置、截图、转写模型缓存。访问 `http://localhost:3015`。

GPU 加速版（需 NVIDIA 显卡 + Container Toolkit）：

```bash
docker-compose -f docker-compose.gpu.yml up --build -d
```

### 方式三：源码部署

```bash
git clone https://github.com/leileistart/BiliNote-Optimized.git
cd BiliNote-Optimized

# 后端
cd backend && pip install -r requirements.txt && python main.py

# 前端（另开终端）
cd BillNote_frontend && pnpm install && pnpm dev   # 没有 pnpm 也可用 npm install / npm run dev
```

访问 `http://localhost:3015`。

## ⚙️ 依赖说明

**FFmpeg**：音频提取与转码必需。Docker 部署已内置；源码部署需自行安装（Windows 下载并加入 PATH，Mac `brew install ffmpeg`，Ubuntu `sudo apt install ffmpeg`）。装好后把 ffmpeg.exe 所在目录填入后端 `backend/.env` 的 `FFMPEG_BIN_PATH`（免改系统 PATH）。

**GPU 加速（可选）**：本地 Faster-Whisper 转写支持 NVIDIA GPU。Windows 安装包已随包内置 CUDA 运行库（1.0.4 起），后端自动检测，有卡走 GPU、无卡回退 CPU，用户无需手动配置；仅源码部署需要自行准备 cuDNN / cuBLAS / CUDA 运行库（可用 `pip install nvidia-cudnn-cu12 nvidia-cublas-cu12 nvidia-cuda-runtime-cu12` 后按设置页提示核对）。

## 📜 License

MIT License

---

欢迎提交 PR、提 issue，一起完善书童 Pageboy。
