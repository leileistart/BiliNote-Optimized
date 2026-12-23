# 书童 Pageboy 交接说明（2026-12-23）

> 适用范围：`feat/pageboy-ui-static` 分支。本轮所有改动都在这个分支上，**master 未动**。
> 读者：下一次接手这个项目的人（或者一周后的自己）。

---

## 0. 一句话

把前端评审结论落地成真实代码，并补齐部署与打包缺口：默认档位改回 medium + 首次引导下载、
YouTube cookiefile、`note_depth` 与 `quality_tier` 解耦、任务状态源收敛到服务端、
GPU 加速包在线下载链路、设置引导页作为默认首屏。

---

## 1. 分支与提交

| 项 | 值 |
| --- | --- |
| 分支 | `feat/pageboy-ui-static`（已推 origin） |
| master | `0013176` baseline，**未改动** |
| 真实代码提交 | `692f732` 四条拍板 + 评审 P0 修复；`73dcf29` 状态源收敛 + GPU 在线下载；本次补缺口 + handoff |
| 静态稿提交 | `a53a61a` → `00cac19`（书童 v2 静态预览，`BillNote_frontend/pageboy-ui-preview-v2/`） |

静态稿只是交付物，不参与 `pnpm build`（已在 `.dockerignore` 里排除，避免拖慢镜像构建）。

---

## 2. 改动清单

### 2.1 前端（`BillNote_frontend/src/`）

| 文件 | 改了什么 |
| --- | --- |
| `App.tsx` | 修 `InitialLanding` 抢先绕过 `OnboardingGuard` 导致引导页不显示 |
| `pages/Onboarding/index.tsx` | 默认首屏即引导页、记住「已看过」；默认档位 medium + 首次引导下载；补手把手安装与安全提示 |
| `pages/SettingPage/transcriber.tsx` | GPU 检测四态（完整 / 缺库 / 无显卡 / 检测失败）+ 自动下载 / 手动安装 / 失败反馈 |
| `components/TranscribeOptions.tsx` | 默认档位 medium |
| `hooks/useTaskPolling.ts` | SSE 改用 `VITE_API_BASE_URL` 同一基址（原先写死 `/api`，反代/桌面壳下会打错主机） |
| `store/workspaceStore/index.ts` | 服务端可用时只认 `/api/tasks`；乐观任务不再污染 `localTasks` |
| `store/taskStore/index.ts` | 新增 `syncServerStatuses()`；本地 persist 退化为缓存；缺席的分页任务不再误判删除 |
| `pages/HomePage/components/transcriptViewer.tsx` | 主题变量替代写死的 slate 色；删掉永远不可用的死播放按钮 |
| `index.css` | 补深色 `--primary-light`；修脆弱的 `--border` |
| `lib/utils.ts` | 新增 `safeFileName` |
| `MarkdownViewer.tsx` / `MarkmapComponent.tsx` | 导出文件名清洗；后缀「总结」改「笔记」 |
| `services/transcriber.ts` | 新增 GPU 包与转写模型相关调用 |

### 2.2 后端（`backend/`）

| 文件 | 改了什么 |
| --- | --- |
| `app/services/transcriber_config_manager.py` | whisper 默认档位 `tiny` → `medium`（不再静默降级） |
| `app/downloaders/youtube_cookie.py`（新增） | Cookie 串 → Netscape 临时文件，600 权限，退出/失败即清理；可给字幕 Session 挂 Cookie |
| `app/downloaders/youtube_downloader.py` / `youtube_subtitle.py` | 接入 cookiefile |
| `app/services/note.py` | 密度校验改用实际 `resolved_style_depth`，不再 `note_depth or quality_tier` |
| `app/db/builtin_providers.json` | Claude 地址修正为 `https://api.anthropic.com/v1/` |
| `app/db/provider_dao.py` | seed 支持补种：不覆盖用户字段，只修复历史占位坏值 |
| `app/services/gpu_pack_download.py`（新增） | 下载 → SHA256 校验 → 解压 → 按 manifest 白名单安装 → 清理；单任务、取消、失败码 |
| `app/routers/config.py` | 新增 `/gpu_pack` 及 `download_status` / `download` / `download_cancel` / `download_reset` |
| `gpu_pack/manifest.json` | 补 `sha256` / `archive` / `download_note`；`download` 仍为 `null`（见 §7） |

### 2.3 部署与打包（本轮末尾补的缺口）

| 文件 | 改了什么 | 解决什么 |
| --- | --- | --- |
| `.dockerignore` | 排除 `BillNote_frontend/.env*`；排除预览与验收截图目录 | 宿主机前端 `.env` 会被烤进 bundle，浏览器直连 `127.0.0.1:8483`，而 compose 里后端只 `expose` → 全站接口连不上 |
| `.env.example` | `WHISPER_MODEL_SIZE` `tiny` → `medium` + 注释；说明 Docker 构建拿不到 `VITE_API_BASE_URL` 是正常的 | 部署默认值与「默认 medium」拍板不一致 |
| `Dockerfile.complete` | supervisord 默认档位 `tiny` → `medium`；预建 `/app/backend/models` 并写明挂卷 | 单镜像下模型不持久化，容器重建要重下 1.5GB |
| `nginx/default.conf`、`nginx/standalone.conf` | 新增 `location /api/task_stream/`：关缓冲、关缓存、读超时 3600s | nginx 默认 60s 无数据会掐断 SSE（后端已有 15s 心跳与 `X-Accel-Buffering: no`，这里再兜一层） |
| `backend/build.bat`、`backend/build.sh` | PyInstaller 增加 `--add-data gpu_pack/manifest.json` | 桌面安装包里没有 manifest，设置页 GPU 检测只能退化到兜底 DLL 清单 |
| `docker-compose.yml` | `mem_limit` 注释与默认档位对齐 | 注释仍写着 large-v3-turbo，已过时 |

---

## 3. 四条拍板落地对照

| 拍板 | 落地位置 | 状态 |
| --- | --- | --- |
| 默认档位改回 medium + 首次引导下载 | `transcriber_config_manager.py`、`.env.example`、`Dockerfile.complete`、引导页 | ✅ |
| 后端补 YouTube `cookiefile` | `youtube_cookie.py` + 两个 downloader | ✅ |
| `note_depth` 与 `quality_tier` 解耦 | `note.py` 密度校验改用 `resolved_style_depth` | ✅ |
| 任务状态源收敛服务端 | `workspaceStore` + `taskStore.syncServerStatuses()` | ✅ |
| slogan「链接放这儿，笔记随后就到。」 | 静态稿 v2 已用；真实界面未强改 | ⚠️ 仅静态稿 |

---

## 4. 验证

已通过：

- `tsc --noEmit`、`vitest`（18/18）、`vite build`、`eslint`（与基线对比无新增）、后端 `py_compile`
- GPU 下载链路逐项实测：无源、非 HTTPS、取消、校验失败不落地、白名单安装、缺文件、临时目录清理

**未实机验证**（别当成已验证）：

- 没有跑过 `docker-compose` 全链路
- 没有实机跑过 GPU 在线下载（`manifest.download` 为 `null`，无源可测）
- 没有在真实桌面安装包里点过一遍

---

## 5. 部署前提

### docker-compose

```bash
git pull                                   # 后端代码来自宿主机 ./backend:/app
docker-compose build frontend              # 前端必须重新构建
docker-compose up -d
```

- 构建前确认 `BillNote_frontend/` 下没有 `.env`（现在 `.dockerignore` 已排除，但别指望它兜住所有写法）
- 模型落在 `./backend/models/whisper`，在挂载卷里，容器重建不丢
- `mem_limit: 8g` 对 medium 够用

### 单镜像（Dockerfile.complete）

```bash
docker build -f Dockerfile.complete -t pageboy-aio .
docker run -d --name pageboy --env-file .env -p 8080:80 \
  -v pageboy-data:/app/backend/data \
  -v pageboy-models:/app/backend/models \
  pageboy-aio
```

不挂 `models` 卷的话，容器一重建就要重下 1.5GB 的 medium。

### 桌面端

安装包默认装到 `%LOCALAPPDATA%\Pageboy`，每用户安装，不需要管理员。

---

## 6. 安装包

- 触发：push `installer-v*` tag → `.github/workflows/windows-installer.yml`
- 本轮测试包 tag：`installer-v1.0.1`
- 产物（Actions 运行页 Artifacts → `Pageboy-<version>-windows-x64`）：
  - `Pageboy_<version>_x64-setup.exe`（NSIS，每用户安装，推荐）
  - `SHA256SUMS.txt`
- 构建约 20 分钟；随包 FFmpeg，**不随包** GPU 运行库（由设置页引导按需安装）

装完自检 5 步：

1. 打开应看到设置引导页（记住「已看过」）
2. 引导页下载 medium 模型
3. 填 LLM 供应商 key
4. 贴一条链接生成
5. 刷新页面，确认任务状态来自服务端而不是本地缓存

---

## 7. 未关闭的缺口

| 缺口 | 影响 | 怎么关 |
| --- | --- | --- |
| `gpu_pack/manifest.json` 的 `download` 仍为 `null` | 设置页如实显示「暂无在线下载源」，只给手动步骤；下载链路已通但没源 | 托管一个 zip（cuDNN 9 + cuBLAS 12），填 `download`（必须 https）与 `sha256`，前端「自动下载」即可用 |
| manifest 要求 `windows-x64` | Docker / Linux 部署里 GPU 那套是空转（CPU 转写正常） | 如需 Linux GPU，走 `docker-compose.gpu.yml` + `Dockerfile.gpu`，不走这套 manifest |
| SSE `onerror` 后会被下一轮 effect 重建 | 若反代彻底不可用，会每 1.5s 重连一次；不影响功能（轮询保底），只是噪音 | 需要时给 `useTaskPolling` 加失败退避 |
| slogan 只落在静态稿 | 真实界面文案未统一 | 单独一轮改文案，不与逻辑改动混在一起 |

---

## 8. MCP / CLI 现状（已有，本轮未改）

- `backend/integrations/mcp_server.py`：5 个工具 `submit_video` / `get_task_status` / `get_note` / `list_tasks` / `cancel_task`
- `backend/cli/pageboy.py` + `client.py`：`submit` / `status` / `wait` / `get` / `list` / `config`（品牌改名后已移除 `bilinote.py` 兼容别名）
- 依赖与测试：`backend/requirements-agent.txt`、`backend/tests/test_mcp_tools.py`

---

## 9. 后续建议（按优先级）

1. 补 GPU 下载源（§7 第一条），这是唯一「功能已写完但用户用不上」的地方
2. 在真实安装包里走一遍 §6 的 5 步自检，把本轮「未实机验证」的部分变成已验证
3. 提示词优化（原计划本轮不做，仍未做）
4. slogan 与界面文案统一
