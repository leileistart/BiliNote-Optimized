# 书童 Pageboy Windows 安装与首次使用说明

这份说明写给第一次使用书童的人，不需要装 Python、Node.js，也不需要找「启动脚本」。
全程只有三件事：**下载安装包 → 双击安装 → 打开后按三步配置**。

---

## 一、下载

1. 打开项目的 GitHub 页面 → 右侧 **Releases**（或 Actions 里最近一次 `Windows Installer` 运行的 Artifacts）。
2. 下载文件名类似 **`Pageboy_1.0.0_x64-setup.exe`** 的安装包（推荐）。
   - 如果你拿到的是 `.msi`，也能装，但它会安装给「所有用户」并且需要管理员权限，一般用不上。
3. 记下同目录里的 `SHA256SUMS.txt`（可选，用于校验文件是否下载完整）。

> 安装包当前没有购买商业代码签名证书，所以 Windows 会提示「未知发布者」。这不代表文件有问题，
> 处理方式见下一节。

---

## 二、安装

1. 双击 `Pageboy_x.x.x_x64-setup.exe`。
2. **如果出现蓝色的「Windows 已保护你的电脑」窗口（SmartScreen）**：
   - 点击窗口里的 **「更多信息」**；
   - 再点 **「仍要运行」**。
   - 如果窗口只有「不运行」按钮，说明系统策略更严格：右键安装包 → **属性** → 勾选 **「解除锁定」** → 确定，然后再双击。
3. 安装向导里一路点「下一步」即可，**不需要管理员权限**，默认位置是：

   ```
   C:\Users\<你的用户名>\AppData\Local\Pageboy
   ```

   这个路径是纯英文、无空格的本用户目录。如果你的 Windows 用户名本身是中文（例如 `C:\Users\张伟\...`），
   请在第 3 页把安装位置改成 **`D:\Pageboy`** 这类纯英文、无空格的路径——后端组件在中文路径下容易启动失败。
4. 安装最后一步会有一个 **「创建桌面快捷方式」** 复选框，勾上就有桌面图标，不勾也可以用「开始菜单 → Pageboy」打开。
5. 点「完成」，书童会自动启动（也可以之后双击桌面 / 开始菜单图标）。

安装完成后：

- 程序目录：`%LOCALAPPDATA%\Pageboy`（安装时选过别的目录就以你选的为准）
- 开始菜单：`Pageboy`
- 卸载入口：`设置 → 应用 → 已安装的应用 → Pageboy → 卸载`，或直接运行 `%LOCALAPPDATA%\Pageboy\uninstall.exe`

---

## 三、首次启动：三步配置

第一次打开会自动进入欢迎引导，共三步，**每一步都可以「稍后设置 / 跳过」**，之后在「设置」里随时补。

### 第 1 步：模型供应商

用于把转写出来的文字总结成笔记。

| 项目 | 说明 |
| --- | --- |
| 供应商名 | 自己起个名字，例如 `DeepSeek` |
| API 地址 | 例如 `https://api.deepseek.com/v1`、`https://api.openai.com/v1`，或你自己的自建兼容地址 |
| API Key | 在对应平台网站上申请后粘贴进来（只保存在你本机的数据库里） |
| 模型名 | 例如 `deepseek-chat`、`gpt-4o-mini`、`qwen-turbo` |

点「保存并下一步」会保存并测试连通性；测试失败不影响继续，可以之后再改。

### 第 2 步：转写引擎

决定「视频里的声音怎么变成文字」。

- **Groq（在线，推荐）**：需要到 https://groq.com/ 申请免费 key，速度快，不用下载模型；
- **必剪 / 快手（在线，免登录）**：什么都不用填，中文效果不错，偶尔限流；
- **Faster Whisper（本地）**：完全离线，但首次要下载 75MB～3GB 的模型，CPU 下比较慢。

这一步里还会显示 **FFmpeg** 的检查结果，见下一节。

### 第 3 步：Cookie（可选）

只有总结 **B 站 / 抖音 / 快手** 这类需要登录态的视频时才需要，YouTube 一般不需要。
现在可以直接点「跳过，进入收件箱」，以后在「设置 → 下载配置」里粘贴。

完成后会直接进入 **收件箱**，把视频链接粘到输入框就能开始生成笔记。

---

## 四、FFmpeg（下载视频 / 抽音频 / 截图必需）

安装包在 CI 构建时**通常会随包附带 FFmpeg**（放在安装目录的 `_internal\ffmpeg\ffmpeg.exe`），
这种情况你什么都不用做，第 2 步里会显示「FFmpeg：已就绪」。

如果第 2 步显示 **「FFmpeg：未检测到」**（例如随包下载失败），按下面做一次即可：

1. 点引导页上的 **「打开 FFmpeg 下载页」**（https://www.gyan.dev/ffmpeg/builds/ ），下载
   `ffmpeg-release-essentials.zip`；
2. 解压压缩包，进入 `bin` 文件夹，找到 `ffmpeg.exe`（顺手把同目录的 `ffprobe.exe` 也带上）；
3. 点引导页上的 **「打开安装目录」**，在打开的文件夹里新建一个名为 `ffmpeg` 的文件夹
   （即 `%LOCALAPPDATA%\Pageboy\ffmpeg`），把 `ffmpeg.exe` 复制进去；
4. 回到引导页点 **「我已放好，重新检测」**，看到「已就绪」就好了（后端会自动重启一次）。

> 也可以把 FFmpeg 装到系统里并把 `bin` 目录加进 PATH，效果一样；但对普通用户来说上面这种方式最省事，
> 也不会污染系统环境变量。

---

## 五、日志与问题排查

| 想找什么 | 位置 |
| --- | --- |
| 后端日志 | `%LOCALAPPDATA%\Pageboy\logs\app.log` |
| 数据库（供应商 / Key / 笔记） | `%LOCALAPPDATA%\Pageboy\pageboy.db`（旧版 `bili_note.db` 首次启动自动改名） |
| 更快的打开方式 | 右下角托盘图标右键 → **「打开日志」**；或应用内「设置 → 桌面端 → 打开日志」 |

启动失败时的常见原因（应用内会有中文提示，托盘图标变红并弹出横幅）：

- **安装路径含中文或空格**：把书童卸载后重装到 `D:\Pageboy` 这类纯英文路径；
- **端口 8483 被占用**：多半是上一次没退干净，任务管理器里结束 `PageboyBackend.exe` 后，
  托盘右键「重启后端」；
- **未检测到 FFmpeg**：见上一节；
- **WebView2 缺失**（极少见，Windows 11 与较新的 Windows 10 自带）：安装向导会自动尝试安装，
  这一步可能需要管理员权限；
- **杀毒软件拦截**：把 `%LOCALAPPDATA%\Pageboy` 加入白名单后重装。

---

## 六、卸载

1. `Win + I` 打开「设置 → 应用 → 已安装的应用」；
2. 找到 **Pageboy** → 右侧「⋯」→ **卸载**；
3. 或者直接运行 `%LOCALAPPDATA%\Pageboy\uninstall.exe`。

卸载会删掉程序目录，**但不会**保留你的笔记和 Key：`pageboy.db` 在程序目录里，会随目录一起删除。
如果你想先备份，卸载前把 `pageboy.db` 复制到别处。

可选项：如果开过「开机自启」，卸载时会一并清理注册表启动项；若仍残留，可在
`任务管理器 → 启动应用` 里禁用。

---

## 七、给维护者：怎么出这个安装包

安装包由 GitHub Actions 自动构建，不需要本地 Windows 机器：

1. 打开仓库 **Actions → Windows Installer → Run workflow**；
   - `bundle_ffmpeg` 默认勾选：构建时下载 FFmpeg 并随包；下载失败会自动跳过，不影响出包；
   - `build_msi` 可选：额外产出一个 MSI（机器级安装，需要管理员）。
2. 或者打一个 `installer-v1.0.0` 形式的 tag 并推送，会自动触发同一条流水线。
3. 运行结束后在页面底部 **Artifacts** 里下载 `Pageboy-<version>-windows-x64`：
   - `Pageboy_<version>_x64-setup.exe`：NSIS 每用户安装包（推荐发给用户）
   - `Pageboy_<version>_x64_zh-CN.msi`：可选 MSI
   - `SHA256SUMS.txt`：校验和
4. 任何一步失败，运行页会把失败步骤写进 Summary，并给出 `error` 注解；
   第 14 步（NSIS 构建）失败时可以下载 `windows-installer-logs-*` 看完整构建日志。

本地手动构建（需要有 Windows + Rust + Python 3.11 + Node 20 + pnpm 9）：

```powershell
# 1. 构建后端 sidecar（产物在 BillNote_frontend\src-tauri\bin）
backend\build.bat

# 2. 构建前端 + 安装包
cd BillNote_frontend
pnpm install
pnpm tauri build --bundles nsis
# 产物：src-tauri\target\release\bundle\nsis\Pageboy_<version>_x64-setup.exe
```

相关配置文件：

- `BillNote_frontend/src-tauri/tauri.conf.json`：`bundle.windows`（NSIS 每用户安装、语言、图标）
- `.github/workflows/windows-installer.yml`：Windows 安装包流水线
