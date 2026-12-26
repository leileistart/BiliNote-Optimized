# 书童 Pageboy：GPU 普适适配、信息分层与依赖托管评估

> 适用版本：1.0.2 之后的设计基线；对应后端 `app/utils/gpu_profile.py`、`app/utils/system_capabilities.py`，
> 前端 `src/components/gpu/GpuGuidanceCard.tsx`、`src/pages/SettingPage/Monitor.tsx`、`src/pages/SettingPage/transcriber.tsx`。

## 1. 问题与目标

旧版 GPU 提示在实机（RTX 4070 Ti SUPER，缺 cuDNN 9 / cuBLAS 12）上暴露三类问题：

1. **把「可选加速未启用」写成疑似故障**：红色「CPU 模式」徽章 + 错误码 + 18 条脱敏路径，新手不知道「不装也能正常用」。
2. **文案绑定特定版本与固定环境**：写死「cuDNN 9」「cuBLAS 12」「把 bin 目录复制到 `_internal\cudnn\bin`」，遇到 CUDA 11 / cuDNN 8、Linux、无 NVIDIA 显卡、AMD 显卡就会误导；且「复制 bin 目录」会造成 `bin\bin` 嵌套。
3. **信息不分主次**：核心结论、操作指引、错误码、目录清单混在一张卡片里。

目标：**不依赖具体显卡型号、盘符或固定 CUDA 版本**，从探测事实动态生成结论与引导；同时把信息分成核心层 / 折叠层 / 详情页。

## 2. 普适性适配方案

### 2.1 后端：运行时画像（不绑定型号与环境）

新增纯标准库模块 `backend/app/utils/gpu_profile.py`，由 `system_capabilities.probe()` 在返回结果上挂载 `profile` 与 `guidance` 两个字段（`/deploy_status` 与 `/system_capabilities` 已透出完整 `capabilities`，无需改接口）：

- **事实来源**：`platform`、`gpu_name`、`driver_version`、`vram_mb`、`reason_code`、`missing`、`checked_paths`。
- **版本推导**：从缺失 DLL 文件名正则解析主版本（`cudnn_ops64_9.dll` → cuDNN 9；`cublas64_12.dll` → cuBLAS 12；`cudart64_11.dll` → CUDA 运行时 11）。`system_capabilities._library_label()` 同理，不再写死 9 / 12。
- **场景码（与硬件型号无关）**：`gpu_ready` / `runtime_missing` / `driver_missing` / `vram_low` / `probe_failed` / `cpu_by_policy` / `cpu_fallback`。
- **目标目录**：优先取本次 `checked_paths` 中真实存在的目录（经后端脱敏），其次取 `gpu_pack/manifest.json` 的 `targets`，最后才用相对路径兜底；绝不凭空拼盘符。
- **动态引导**：按场景与平台生成 `headline`、`impact`、`prerequisites`、`steps`（每步含 `action` + `expected`）、`pitfalls`（症状 → 原因 → 怎么办）、`success_criteria`、`diagnostics`。
  - Windows 缺运行库 → 下载/解压/复制 dll/重新检测的分步指引，明确「复制 dll 文件，不要把整个 bin 目录再复制一层」；
  - 非 Windows 缺运行库 → 系统动态链接器与官方安装说明，不出现 `bin\bin`；
  - 无 NVIDIA 设备 → 明确「CPU 转写可用，不影响生成笔记」，不假装驱动坏了；
  - 显存不足 / 探测超时 / 安全模式 / 冷却 → 各自的退路与恢复动作。

保持既有 9 个 `reason_code` 稳定（`backend/app/enmus/error_code.py` 四段式文案、`task_failure_copy.py` 不受影响）。

### 2.2 平台与显卡差异矩阵

| 用户环境 | 探测结论 | 核心提示 | 引导 |
|---|---|---|---|
| Windows + NVIDIA + DLL 齐全 | `gpu_ready` | GPU 加速已就绪 | 无步骤 |
| Windows + NVIDIA + 缺 DLL | `runtime_missing` | 硬件正常，缺运行库；不装也能用 | 按实际缺失文件名主版本给步骤 |
| Windows + 无 NVIDIA / 驱动异常 | `driver_missing` | 未检测到 CUDA 设备；CPU 照常用 | 官方驱动安装；无卡则保持 CPU |
| 显存 < 2048 MB | `vram_low` | 显存偏小，已回退 CPU | 调小档位 |
| 子进程崩溃 / 超时 | `probe_failed` | 检测未完成，保守 CPU，后端不退出 | 重新检测 / 安全模式 |
| 用户设 `WHISPER_DEVICE=cpu` / 安全模式 / 冷却 | `cpu_by_policy` | 保护策略生效，非故障 | 可选重新启用 GPU |
| Linux / macOS | 按 `ctranslate2.get_cuda_device_count()` 与实际 `.so` 判定 | 平台相应结论 | 系统包管理 / 官方安装，无 Windows 路径 |

## 3. 信息分层方案

### 3.1 分层定义

| 层级 | 直接显示 | 折叠 / 详情页 |
|---|---|---|
| **核心层**（所有页面首屏） | 状态徽章、一句话结论（含「不影响使用」）、影响说明、重新检测 / 打开安装目录按钮 | — |
| **引导层**（仅未就绪时） | 前置条件、编号步骤（动作 + 预期结果）、完成判据 | 常见卡点（默认折叠，点开看症状/原因/怎么办） |
| **详情层**（默认折叠） | 折叠摘要「技术详情（硬件 / 错误码 / 已检查目录 X/Y）」 | 显卡型号、显存、驱动、设备策略、错误码、探测时间、原始原因、18 条目录清单与来源、安全模式/冷却详情 |
| **详情页**（部署监控） | 后端状态、GPU 核心与引导、Whisper 模型大小与下载状态、FFmpeg 状态 | 模型检查路径与本地模型列表、FFmpeg 候选路径完整清单 |

### 3.2 前后对比与精简

- 旧版「设备与性能」卡片同时摊开：设备策略长解释、原始 reason、硬件明细表、安全模式按钮、档位推荐、硬编码缺库块、18 条目录清单、GPU 加速包说明。
- 新版：核心结论 + 动态引导 + 一个折叠详情；硬件明细与目录清单不再重复出现；`Monitor.tsx` 与 `transcriber.tsx` 共用 `GpuGuidanceCard.tsx`，口径一致。
- 实际显示量：首屏可见技术路径从 **18 条降为 0 条**（全部折进详情）；错误码从主视图移入详情；缺库文案由硬编码改为按场景动态生成。

## 4. 运行依赖审计与 GitHub 托管可行性

### 4.1 依赖分类（哪些已经随包，哪些可能缺）

| 类别 | 具体内容 | 当前分发方式 | 用户环境缺失风险 |
|---|---|---|---|
| 后端 Python 依赖 | `backend/requirements.txt` 134 项（FastAPI/SQLAlchemy/httpx/ctranslate2/faster-whisper/yt-dlp 等） | PyInstaller 打包进 `PageboyBackend` sidecar（`backend/build.bat`） | 低：安装包已带；源码运行需自行安装 |
| 前端与桌面壳 | pnpm 依赖、Tauri 运行时、WebView2 | 打进安装包 | 低：Win10/11 自带 WebView2；旧系统需补装 |
| 媒体工具 | FFmpeg / ffprobe | GitHub Actions 从 gyan.dev 下载并随包（约 +40MB） | 低：安装包已带；源码运行需 PATH 或 `FFMPEG_BIN_PATH` |
| **GPU 运行库** | cuDNN 9 / cuBLAS 12 / CUDA 12 运行库 DLL，约 1.0–1.4 GB | 原为**不随包**；**1.0.4 起已改为随包内置**（见 §6），`download: null` 保留 | 原为**高**；随包后对安装包用户降为**低**，仅源码部署需自行准备 |
| 系统运行库 | VC++ 2015–2022 Redistributable、NVIDIA 驱动 | 依赖用户系统 / 用户自行安装 | 中：全新 Windows 可能缺 VC++ 运行库 |
| Whisper 模型权重 | tiny/base/small/medium/large-v3-turbo | 首次使用时在线下载 | 中：离线环境需手动放模型目录 |

### 4.2 GitHub 托管可行性（2026-12 现行限制）

| 方式 | 限制 | 对 GPU 运行库的结论 |
|---|---|---|
| 普通 Git 仓库 | 单文件 >50 MiB 警告、**>100 MiB 直接拒绝 push**；仓库建议 <1 GB、强烈建议 <5 GB | **不可行**（单个 zip 就超 1 GB） |
| Git LFS | 免费 10 GiB 存储 + 10 GiB/月流量，单文件 ≤2 GiB；fork 与 Actions 拉取都计入流量，超额阻断；移除对象需重建仓库 | **不推荐**：一次 1.2 GB 的分发就吃掉 12% 月流量，且法律主体仍是仓库拥有者 |
| GitHub Release 资产 | 单资产 ≤2 GiB、每个 Release ≤1000 资产，**总量与下载流量不限** | **技术上可行**：现有 `gpu_pack_download.py` 已支持 HTTPS + SHA256 + 白名单安装；但**受 NVIDIA 许可约束，见下节** |

### 4.3 适合纳入仓库的资源清单

建议**只把文本与小体积元数据放仓库**，大二进制走外部或用户本机获取：

- `backend/gpu_pack/manifest.json`：版本、必需/可选 DLL 清单、目标目录、下载源与 SHA256（文本，必留）
- `docs/pageboy-gpu-adaptation.md`（本文档）
- `docs/gpu-runtime-setup.md`（可选：按主版本整理的官方下载入口与离线核对表）
- `scripts/check_gpu_pack.py`（可选：校验本地 DLL 清单与 SHA256 的离线脚本）
- 仓库内**不提交**：`*.dll`、`*.zip`、`*.whl`、NVIDIA 运行库包、Whisper 模型权重、FFmpeg 二进制。

### 4.4 主要风险

1. **NVIDIA 许可与分发条款（首要风险）**：NVIDIA 软件许可允许将可分发二进制**作为应用软件的一部分**分发，要求应用具备实质附加功能、分发部分仅由本应用访问、随附一致的分发条款，且不得暗示官方背书；单独把裸 DLL 公开挂在仓库供任意下载，难以满足「作为应用一部分」的条件，还会触发注册/EULA 与合规风险。cuDNN / cuBLAS 版本必须与 ctranslate2 预编译 wheel 的 ABI 匹配，错版本可能原生崩溃。
2. **体积与网络**：1.2 GB 包对国内用户下载慢，离线机房无法访问 GitHub。
3. **LFS 计费与不可逆**：免费额度用尽后公开仓库也会断流；历史里的 LFS 对象无法简单清除。
4. **版本碎片**：CUDA 11/12/13、cuDNN 8/9 与不同 ctranslate2 版本组合，全量托管会导致矩阵爆炸。
5. **安全与完整性**：第三方来源 DLL 若被篡改，安装进 `_internal` 后可能加载任意代码；必须 HTTPS + SHA256 校验 + 只装白名单文件（现有下载器已实现，但下载源本身须可信）。
6. **FFmpeg 许可**：当前 CI 使用 gyan.dev 的 GPL 构建随包，需留意 GPL 合规与源码提供义务。

### 4.5 替代处理建议（推荐路径）

1. **首选：不托管 NVIDIA 二进制，走「官方下载引导 + 本机包自动发现」**
   - 引导文案按实际缺失文件名主版本给官方下载入口；
   - 有 Python/pip 的用户可直接 `pip install nvidia-cudnn-cu12 nvidia-cublas-cu12`——`cuda_runtime._site_packages_nvidia_dirs()` 已自动扫描 `site-packages/nvidia/{cudnn,cublas,cuda_runtime}/bin`，装完点「重新检测」即可，**仓库零托管**；
   - 无 Python 的用户解压 NVIDIA 官方 zip，把 `bin` 里的 dll 文件复制到提示的目标目录（按钮「打开安装目录」一键直达）。
2. **次选：在 GitHub Release 托管自研合规运行库包（需先确认许可）**
   - 仅当确认符合 NVIDIA 分发条款（或改用可接受许可的实现）时，按主版本拆包（每个 <2 GiB），填 `manifest.json` 的 `download` + `sha256`，复用现有「自动下载并安装」链路；不要把包提交进 Git 或 LFS。
3. **离线机房**：由管理员在合规渠道获取对应版本运行库，按 manifest 的 `targets` 与 `files` 手工放置，再用 SHA256 自检。
4. **错误码与文案**：继续沿用场景码 + 动态引导，避免把「CUDA 12 + cuDNN 9」写进产品文案；新增主版本时只更新 `manifest.json` 与文件名解析规则。

## 5. 本次落地改动

- 新增 `backend/app/utils/gpu_profile.py` 与 `backend/tests/test_gpu_profile.py`（7 个用例）
- `backend/app/utils/system_capabilities.py`：按缺失文件名推导版本标签，挂载 `profile` / `guidance`
- `backend/app/utils/cuda_runtime.py`、`backend/app/transcriber/whisper_device.py`、`backend/app/services/gpu_pack.py`、`backend/gpu_pack/manifest.json`：去掉写死的 cuDNN 9 / cuBLAS 12 文案与错误的目录复制描述
- 新增 `BillNote_frontend/src/components/gpu/GpuGuidanceCard.tsx`，更新 `services/system.ts` 类型
- 改造 `Monitor.tsx` 与 `transcriber.tsx`：统一核心结论 + 动态引导 + 折叠详情

验证：后端 GPU 相关测试 55 passed；前端 vitest 18/18、生产构建通过；mock 数据下 CDP 实测两个页面无控制台异常。

## 6. A 方案落地：随包内置运行库，回归「打开即用」（1.0.4 起）

对照原项目 BiliNote 的做法（源码环境靠 `torch` 传递依赖装 `nvidia-cudnn-cu12` 等 wheel，`whisper.py` 顶部注册 `site-packages/nvidia/*/bin`，找不到静默回退 CPU，用户侧零教程），本项目此前分叉的根因是 **PyInstaller 不收集动态加载的 DLL**，而 CI 的 `09b` 步骤默认关闭。1.0.4 起按 A 方案收敛：

| 改动 | 文件 | 内容 |
|---|---|---|
| 打包默认随包 | `.github/workflows/windows-installer.yml` | `09b` 默认开启（push tag 与手动构建均执行）；补 `nvidia-cuda-runtime-cu12`，复制 `cudart64_12.dll`；递归收集 DLL 并校验 5 个必需文件非空 |
| 失败即阻断 | 同上 `11b` / `16` | 必需 DLL 未落盘直接让构建失败，杜绝再发布缺库安装包 |
| manifest 对齐 | `backend/gpu_pack/manifest.json`、`app/services/gpu_pack.py`、`tests/test_gpu_pack.py` | `status: bundled`，`files` 纳入 `cublasLt64_12.dll` / `cudart64_12.dll`，note 改为「已随包，无需手动补库」 |
| 界面回归一句话 | `GpuGuidanceCard.tsx`、`Monitor.tsx`、`transcriber.tsx` | 首屏只显示「GPU 加速已就绪」或「CPU 转写，不影响使用」；补库步骤、重新检测、打开安装目录、设备策略、安全模式开关、硬件推荐、GPU 加速包块全部收进默认折叠的高级设置 |
| 文档与脚本 | `README.md`、`.workbuddy/scripts/fix-cudnn.*` | README 新增 Windows 安装包入口与「1.0.4 起随包内置」说明；补库脚本标注「仅源码部署适用」 |

**保留的兜底**：`cuda_runtime` 预检、`whisper_device.resolve_device`、安全模式与 7 天冷却不变。无独显 / 驱动 < 527.41 / 原生层异常仍自动 CPU，功能不中断。

**用户侧边界**：安装包用户零操作；首次生成笔记需联网下载一次 Whisper 模型并填写 AI 模型 API Key；极少数全新 Windows 若缺 VC++ 2015–2022 运行库需另行补装（本次未纳入 NSIS 静默安装）。

**代价**：安装包体积由约 200 MB 增至约 1 GB+，换取零基础用户不再接触 cuDNN。
