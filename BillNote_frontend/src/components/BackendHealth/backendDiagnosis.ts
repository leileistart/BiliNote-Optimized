import type { BackendEnvCheck } from '@/services/desktop'

// 把「后端起不来」翻译成用户能看懂、能动手的中文原因。
// 数据来源两路：
//  1. Rust 侧 check_backend_environment（路径 / 端口 / ffmpeg / 目录可写性）
//  2. sidecar stderr ring buffer（依赖缺失这类只能从 traceback 里读）

export interface StartupFailureReason {
  key: string
  title: string
  detail: string
}

// Python ImportError / PyInstaller 解压失败的典型特征串
const MISSING_DEP_PATTERN =
  /ModuleNotFoundError|No module named|ImportError|cannot import name|DLL load failed|_internal|Failed to load Python DLL/i

export function diagnoseStartupFailure(
  env: BackendEnvCheck | null,
  stderrLines: string[],
): StartupFailureReason[] {
  if (!env) return []

  const reasons: StartupFailureReason[] = []

  if (env.path_has_non_ascii) {
    reasons.push({
      key: 'path_non_ascii',
      title: '安装路径含中文',
      detail: `当前路径「${env.exe_path}」含有中文或其它非 ASCII 字符，后端解压 _internal 依赖时经常直接失败。请把 BiliNote 安装到纯英文路径（例如 C:\\BiliNote）。`,
    })
  }

  if (env.path_has_space) {
    reasons.push({
      key: 'path_space',
      title: '安装路径含空格',
      detail: `当前路径「${env.exe_path}」含有空格，PyInstaller sidecar 在这种路径下偶尔启动失败。建议改到无空格目录（例如 C:\\BiliNote）。`,
    })
  }

  if (env.port_in_use) {
    reasons.push({
      key: 'port_in_use',
      title: `端口 ${env.port} 被占用`,
      detail:
        `后端无法绑定 127.0.0.1:${env.port}，常见原因是上次异常退出残留的后端进程，或其它程序占用了该端口。` +
        `可在任务管理器里结束占用进程（或结束残留的 BiliNoteBackend）后点「重试」；` +
        `也可以设置环境变量 BACKEND_PORT=8484 换一个端口后重新打开 BiliNote。`,
    })
  }

  if (env.webview2_available === false) {
    reasons.push({
      key: 'webview2_missing',
      title: '缺少 Edge WebView2 运行时',
      detail:
        'BiliNote 桌面窗口依赖 Microsoft Edge WebView2 才能显示界面。请安装「Microsoft Edge WebView2 Runtime」后重新打开；' +
        'Windows 10/11 通常已自带，缺失多见于精简版系统。',
    })
  }

  if (!env.ffmpeg_available) {
    reasons.push({
      key: 'missing_ffmpeg',
      title: '未检测到 FFmpeg',
      detail:
        '下载视频、抽取音频、截取画面都依赖 FFmpeg。请安装 FFmpeg 并加入系统 PATH（Windows 可下载压缩包解压后把 bin 目录加到 PATH），或在配置文件里指定 FFMPEG_BIN_PATH 后重启。',
    })
  }

  const depLine = [...stderrLines].reverse().find(line => MISSING_DEP_PATTERN.test(line))
  if (depLine) {
    reasons.push({
      key: 'missing_dependency',
      title: '后端依赖缺失或损坏',
      detail: `启动日志里出现了依赖加载错误：${depLine.trim()}。通常是安装包解压不完整（缺 _internal 目录）或缺系统运行库，建议重新安装 BiliNote。`,
    })
  }

  if (!env.parent_writable) {
    reasons.push({
      key: 'readonly_install',
      title: '安装目录不可写',
      detail: `后端需要在该目录写日志和配置，但当前没有写权限：「${env.exe_path}」。请换到用户可写目录安装（不要装在需要管理员权限的系统目录）。`,
    })
  }

  return reasons
}
