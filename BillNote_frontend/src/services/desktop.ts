// 桌面端（Tauri）能力封装：开机自启、启动环境体检、打开后端日志。
// Web 端没有这些命令，调用方先用 isDesktop 判断再调用。

export const isDesktop =
  typeof window !== 'undefined' && '__TAURI_INTERNALS__' in window

export interface BackendEnvCheck {
  exe_path: string
  path_has_non_ascii: boolean
  path_has_space: boolean
  parent_writable: boolean
  port: number
  port_in_use: boolean
  ffmpeg_available: boolean
  ffmpeg_path: string | null
  log_path: string
  platform: string
  /** WebView2 运行时是否可用（Windows 专用；缺失时窗口无法渲染） */
  webview2_available?: boolean
  webview2_version?: string | null
}

// 动态 import @tauri-apps/api：纯 web 构建时不会把桌面端 API 打进首屏
async function invoke<T>(command: string, args?: Record<string, unknown>): Promise<T> {
  const { invoke: call } = await import('@tauri-apps/api/core')
  return call<T>(command, args)
}

/** 读取系统里的开机自启状态（默认关闭，只有用户手动打开过才是 true） */
export async function getAutostartEnabled(): Promise<boolean> {
  return invoke<boolean>('get_autostart_enabled')
}

/** 打开/关闭开机自启：Windows 写当前用户注册表 Run 项，macOS 用 LaunchAgent，均不需要管理员权限 */
export async function setAutostartEnabled(enabled: boolean): Promise<void> {
  await invoke('set_autostart_enabled', { enabled })
}

/** 启动失败时的环境体检：路径 / 端口 / FFmpeg / 日志位置 */
export async function checkBackendEnvironment(): Promise<BackendEnvCheck> {
  return invoke<BackendEnvCheck>('check_backend_environment')
}

/** 用系统默认程序打开后端 app.log，返回实际打开的文件或目录路径 */
export async function openBackendLog(): Promise<string> {
  return invoke<string>('open_backend_log')
}

/** 打开安装目录：用于引导用户把 ffmpeg.exe 放进 <安装目录>\ffmpeg */
export async function openInstallDirectory(): Promise<string> {
  return invoke<string>('open_install_directory')
}

/** 重启后端 sidecar：改完 FFmpeg 位置后让它重新读一次环境变量 */
export async function restartBackendSidecar(): Promise<void> {
  await invoke('restart_backend_sidecar')
}

/** 用系统默认浏览器打开外部链接（原文时间戳 / FFmpeg 下载页等）；未设置默认浏览器时回退 Edge / Chrome */
export async function openExternalUrl(url: string): Promise<void> {
  const { open } = await import('@tauri-apps/plugin-shell')
  try {
    await open(url)
  } catch {
    try {
      await open(url, 'msedge')
    } catch {
      await open(url, 'chrome')
    }
  }
}
