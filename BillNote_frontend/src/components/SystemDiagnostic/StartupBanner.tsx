import { useEffect, useState } from 'react'
import { openBackendLog, openInstallDirectory, restartBackendSidecar } from '@/services/desktop'

// 桌面端启动诊断横幅。监听 Tauri 侧 emit 的 backend-warning / backend-terminated。
// 只在 Tauri 环境生效；纯 web 环境（无 window.__TAURI_INTERNALS__）下静默不挂载。
//
// 2.5.0 P0：横幅补全为「有原因 + 有动作」——
//   - 安装路径含中文/空格、目录不可写
//   - WebView2 运行时缺失
//   - 端口 8483 被占用（并指出占用程序 / PID）
//   - 上次残留的后端已自动清理
// 每种情况都给出「打开日志 / 重试后端 / 打开安装目录」，用户不用猜下一步做什么。

type Severity = 'info' | 'warning' | 'error'

interface DiagnosticPayload {
  /** install_path | webview2_missing | port_in_use | port_recovered */
  kind?: string
  title?: string
  detail?: string
  exe_path?: string
  path_has_non_ascii?: boolean
  path_has_space?: boolean
  parent_writable?: boolean
  port?: number
  log_path?: string
  webview2_available?: boolean
  webview2_version?: string | null
}

interface BannerState {
  severity: Severity
  title: string
  detail: string
  logPath?: string
  payload?: DiagnosticPayload
  dismissible: boolean
}

const isTauri = typeof window !== 'undefined' && '__TAURI_INTERNALS__' in window

function describeWarning(payload: DiagnosticPayload): { title: string; detail: string } {
  // Rust 侧已经写好中文标题/详情时直接采用（信息最全，含占用程序 PID、日志路径）
  if (payload.title || payload.detail) {
    return {
      title: payload.title || '启动提示',
      detail: payload.detail || '',
    }
  }

  const parts: string[] = []
  if (payload.path_has_non_ascii) {
    parts.push('安装路径包含非 ASCII 字符（中文 / 日文等）')
  }
  if (payload.path_has_space) {
    parts.push('安装路径包含空格')
  }
  if (payload.parent_writable === false) {
    parts.push('安装目录不可写（缺少权限或只读）')
  }
  return {
    title: '检测到可能导致后端启动失败的安装路径',
    detail:
      `${parts.join('；')}。\n` +
      '建议把 BiliNote 重新安装到一个纯英文、无空格、可写的路径下（如 C:\\BiliNote\\ 或 /Applications/）。\n' +
      `当前路径：${payload.exe_path || '未知'}`,
  }
}

const StartupBanner = () => {
  const [banner, setBanner] = useState<BannerState | null>(null)
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')

  useEffect(() => {
    if (!isTauri) return

    let unlisteners: Array<() => void> = []

    ;(async () => {
      const { listen } = await import('@tauri-apps/api/event')

      const offWarning = await listen<DiagnosticPayload>('backend-warning', event => {
        const payload = event.payload || {}
        const { title, detail } = describeWarning(payload)
        setBanner({
          severity: payload.kind === 'port_recovered' ? 'info' : 'warning',
          title,
          detail,
          logPath: payload.log_path,
          payload,
          dismissible: true,
        })
      })

      const offTerminated = await listen<number | null>('backend-terminated', event => {
        setBanner({
          severity: 'error',
          title: '后端进程已退出',
          detail: `退出码：${event.payload ?? '未知'}。可以点「重试后端」重新拉起；仍失败请打开日志查看最后几行。`,
          dismissible: false,
        })
      })

      // 后端被「重试后端」拉起来后 / Rust ready-probe 检测到新 sidecar 真的就绪后，
      // 自动清掉 terminated 横幅，避免误以为一直是坏的。
      const offRestarted = await listen('backend-restarted', () => {
        setBanner(b => (b?.severity === 'error' ? null : b))
      })
      const offReady = await listen('backend-ready', () => {
        setBanner(b => (b?.severity === 'error' ? null : b))
      })

      // backend-error 是 sidecar stderr，量大噪音多，这里不直接展示，留给日志面板。
      unlisteners = [offWarning, offTerminated, offRestarted, offReady]
    })()

    return () => {
      unlisteners.forEach(fn => fn())
    }
  }, [])

  if (!banner) return null

  const colorByLevel: Record<Severity, string> = {
    info: 'bg-blue-50 border-blue-300 text-blue-900',
    warning: 'bg-amber-50 border-amber-300 text-amber-900',
    error: 'bg-red-50 border-red-300 text-red-900',
  }

  const iconByLevel: Record<Severity, string> = {
    info: 'ℹ️',
    warning: '⚠️',
    error: '✕',
  }

  const handleOpenLog = async () => {
    setBusy(true)
    setNotice('')
    try {
      const path = await openBackendLog()
      setNotice(`已打开：${path}`)
    } catch (e: unknown) {
      setNotice(typeof e === 'string' ? e : '打开日志失败（可能还没生成日志文件）')
    } finally {
      setBusy(false)
    }
  }

  const handleRetry = async () => {
    setBusy(true)
    setNotice('正在重启后端…')
    try {
      await restartBackendSidecar()
      setNotice('已发出重启请求，稍等几秒后会自动连上')
    } catch (e: unknown) {
      setNotice(typeof e === 'string' ? e : '重启后端失败')
    } finally {
      setBusy(false)
    }
  }

  const handleOpenInstallDir = async () => {
    setBusy(true)
    try {
      await openInstallDirectory()
    } catch {
      setNotice('打开安装目录失败')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div
      className={`fixed left-0 right-0 top-0 z-[9999] flex items-start gap-3 border-b px-4 py-2 text-sm shadow-sm ${colorByLevel[banner.severity]}`}
    >
      <span className="text-lg">{iconByLevel[banner.severity]}</span>
      <div className="flex-1 min-w-0">
        <div className="font-medium">{banner.title}</div>
        <pre className="mt-0.5 whitespace-pre-wrap break-words font-sans text-xs opacity-90">
          {banner.detail}
        </pre>
        {(banner.logPath || banner.severity === 'error' || banner.payload?.kind === 'port_in_use') && (
          <div className="mt-1 flex flex-wrap items-center gap-2 text-xs">
            <button
              type="button"
              className="rounded border border-current/30 px-2 py-0.5 hover:bg-black/10 disabled:opacity-50"
              disabled={busy}
              onClick={handleOpenLog}
            >
              打开日志
            </button>
            <button
              type="button"
              className="rounded border border-current/30 px-2 py-0.5 hover:bg-black/10 disabled:opacity-50"
              disabled={busy}
              onClick={handleRetry}
            >
              重试后端
            </button>
            <button
              type="button"
              className="rounded border border-current/30 px-2 py-0.5 hover:bg-black/10 disabled:opacity-50"
              disabled={busy}
              onClick={handleOpenInstallDir}
            >
              打开安装目录
            </button>
            {banner.logPath && (
              <span className="break-all font-mono opacity-70">日志：{banner.logPath}</span>
            )}
          </div>
        )}
        {notice && <div className="mt-1 text-xs opacity-80">{notice}</div>}
      </div>
      {banner.dismissible && (
        <button
          className="shrink-0 rounded px-2 py-0.5 text-xs hover:bg-black/10"
          onClick={() => setBanner(null)}
        >
          知道了
        </button>
      )}
    </div>
  )
}

export default StartupBanner
