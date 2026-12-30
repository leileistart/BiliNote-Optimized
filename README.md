<div align="center">
  <img src="./doc/icon.svg" alt="书童 Pageboy" width="72" />
  <h1>书童 Pageboy</h1>
  <p><i>链接放这儿，笔记随后就到。</i></p>
  <p>
    <img src="https://img.shields.io/badge/license-MIT-blue.svg" />
    <img src="https://img.shields.io/badge/frontend-react%2019-blue" />
    <img src="https://img.shields.io/badge/backend-fastapi-green" />
  </p>
</div>

---

## 项目简介

书童 Pageboy 是一个在本地运行的 AI 笔记工具。将视频或播客链接提交后，它自动完成内容获取、语音转写与文本整理，输出两份文档：一份结构化的阅读笔记，和一份经过书面化整理的完整原文。

支持哔哩哔哩、YouTube、抖音、快手的视频，小红书图文笔记，小宇宙播客，以及本地音视频文件。

全部处理均在本地完成，笔记与音视频数据不会上传至第三方服务器。

## 核心功能

**结构化笔记**

笔记按内容划分章节、提炼要点，关键位置自动配图。点击笔记中的时间戳，可直接跳转到原视频的对应位置。

**笔记 + 原文，双份产出**

除笔记外，同时整理一份完整的书面原文：去除口语赘词与广告内容，规范标点与分段，原意不变。阅读页提供笔记、原文与左右对照三种视图，随时切换。

**AI 问答**

在笔记页面直接提问，例如"这期视频的核心观点是什么""第三十分钟提到的工具叫什么"。回答基于笔记与原文生成，并标注出处。

**思维导图**

一键将笔记转为思维导图。访谈、课程等结构复杂的长内容，可先掌握脉络，再决定是否细读。

**导出与归档**

支持复制、导出 Markdown 与 PDF，格式对 Obsidian 友好，可直接纳入个人知识库。

**浏览器插件**

提供 Chrome / Edge / Firefox 插件。在视频页面点击工具栏按钮即可生成笔记，无需打开主程序。

## 界面预览

首页 —— 粘贴链接，等待整理完成：

![首页](./docs/showcase/assets/hero-generate.png)

阅读页 —— 笔记与原文左右对照：

![对照阅读](./docs/showcase/assets/reading-compare.png)

思维导图 —— 长内容结构一目了然：

![思维导图](./docs/showcase/assets/mindmap.png)

夜读模式：

![夜读模式](./docs/showcase/assets/reading-dark.png)

笔记库 —— 按来源、星标与时间管理全部笔记：

![笔记库](./docs/showcase/assets/library.png)

## 安装与使用

### 方式一：Windows 安装包（推荐）

1. 到 [Releases](https://github.com/leileistart/BiliNote-Optimized/releases/latest) 下载 `Pageboy_<版本>_x64-setup.exe`，双击安装
2. 启动后完成两项配置：「设置 → 模型供应商」填入 AI 服务 API Key（DeepSeek、OpenAI、Qwen 等均可）；「设置 → 音频转写配置」选择转写引擎
3. 回到首页，粘贴链接开始使用

安装包已内置 FFmpeg 与 CUDA 运行库：检测到 NVIDIA 显卡时自动启用 GPU 加速，否则回退 CPU 运行。首次生成笔记需联网下载一次转写模型。

### 方式二：Docker

```bash
docker run -d -p 3015:80 \
  -v pageboy-data:/app/backend/data \
  -v pageboy-config:/app/backend/config \
  -v pageboy-static:/app/backend/static \
  -v pageboy-models:/app/backend/models \
  --name pageboy ghcr.io/leileistart/bilinote-optimized:latest
```

访问 `http://localhost:3015`。四个数据卷分别保存笔记库、配置、截图与转写模型，升级容器不丢数据。

NVIDIA GPU 加速版（需 Container Toolkit）：

```bash
docker-compose -f docker-compose.gpu.yml up --build -d
```

### 方式三：源码运行

```bash
git clone https://github.com/leileistart/BiliNote-Optimized.git
cd BiliNote-Optimized

# 后端（Python 3.11）
cd backend && pip install -r requirements.txt && python main.py

# 前端（另开终端，Node 20+）
cd BillNote_frontend && pnpm install && pnpm dev
```

访问 `http://localhost:3015`。源码方式需自行安装 FFmpeg：macOS `brew install ffmpeg`，Ubuntu `sudo apt install ffmpeg`，Windows 下载后将路径填入 `backend/.env` 的 `FFMPEG_BIN_PATH`。

已 clone 本仓库的 Windows 用户，也可双击根目录的 `run.bat` 直接启动。

## 使用说明

- **需要登录态的平台**：在「设置 → 下载配置」中导入 Cookie。最省事是装 Pageboy 浏览器插件后在插件「下载配置」页点「全部同步」；不想装插件可用 Cookie-Editor 导出 JSON，整段粘进输入框自动识别平台与必要字段；手工填写仍保留作兜底。Cookie 只写本机，页面不回显明文
- **小宇宙播客**：纯音频内容，无需 Cookie，截图等视频专属选项自动停用
- **浏览器插件**：在 Releases 页下载对应浏览器的压缩包安装

## Agent / MCP 接入

书童后端已提供 `/api/agent/tasks` 系列接口与标准 MCP stdio 服务（`backend/integrations/mcp_server.py`），可让 Claude / WorkBuddy 等 AI 助手直接提交视频并取回笔记。

前置条件：源码部署 + Python 3.10+ + `pip install -r backend/requirements-agent.txt` + 书童后端已启动（默认 `127.0.0.1:8483`）。**Windows 安装包当前未内置 MCP 脚本**，安装包用户如需使用请以源码方式运行。

在 Agent 客户端配置中注册一次（如 `~/.workbuddy/mcp.json` 或 `claude_desktop_config.json`），重启客户端即可：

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

提供 5 个工具：`submit_video`（立刻返回 `task_id`）、`get_task_status`、`get_note`、`list_tasks`、`cancel_task`。非本机访问时在 `env` 中补 `PAGEBOY_TOKEN`（从「设置 → 手机投递」获取），不要把令牌提交进 Git。设置页「Agent / MCP 接入」也提供了一键复制与连通性自检。

## 许可

本项目基于 MIT 协议开源，是 [BiliNote](https://github.com/JefferyHcool/BiliNote) 的衍生版本，与原作者无隶属关系，归属说明见 [NOTICE](./NOTICE)。

欢迎提交 issue 与 PR。
