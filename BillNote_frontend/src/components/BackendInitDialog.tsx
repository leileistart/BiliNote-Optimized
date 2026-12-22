import { useEffect, useMemo, useState } from 'react'
import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Button } from '@/components/ui/button'
import { AlertTriangle, Clipboard, FileText, Loader2, RotateCcw } from 'lucide-react'
import { useBackendEvents } from '@/components/BackendHealth/useBackendEvents'
import { diagnoseStartupFailure } from '@/components/BackendHealth/backendDiagnosis'
import { checkBackendEnvironment, openBackendLog, type BackendEnvCheck } from '@/services/desktop'

// 失败态预览里最多展示几行 stderr。比这还多就请用户去 copyLogs() 拷出来。
const STDERR_PREVIEW_LINES = 6

interface Props {
  /** 加载中：显示转圈对话框 */
  open: boolean
  /** 启动失败：显示错误 + 重启/复制日志按钮 */
  failed?: boolean
  /** 失败原因（来自 useCheckBackend.lastError 或 Tauri 事件 payload） */
  lastError?: string | null
  /** 重新走一遍 useCheckBackend 的轮询（不重启 sidecar） */
  onRetry?: () => void
}

// 加载中 + 启动失败两个状态合并在一个 dialog 里。
// 失败态比加载态更紧急：用户能看到具体的中文原因 + 一键重试 + 打开日志，
// 而不是面对一个永远转圈的对话框。
function BackendInitDialog({ open, failed = false, lastError = null, onRetry }: Props) {
  const { isTauri, restart, copyLogs, logs } = useBackendEvents()
  const [restarting, setRestarting] = useState(false)
  const [copyResult, setCopyResult] = useState<'idle' | 'ok' | 'fail'>('idle')
  const [envCheck, setEnvCheck] = useState<BackendEnvCheck | null>(null)
  const [logError, setLogError] = useState<string | null>(null)

  // 失败时问一次 Rust 侧的环境体检：路径是否含中文、端口是否被占、ffmpeg 在不在
  useEffect(() => {
    if (!failed || !isTauri) return
    let cancelled = false
    checkBackendEnvironment()
      .then((result) => {
        if (!cancelled) setEnvCheck(result)
      })
      .catch(() => {
        // 体检失败不影响展示基础错误信息
      })
    return () => {
      cancelled = true
    }
  }, [failed, isTauri])

  // 从 ring buffer 里挑最后几行 stderr —— 它们比 lastError（hook 自己总结的那句）信息密度更高，
  // 通常 Python traceback 的最后一行就是真正的错误类型 + 消息
  const stderrLines = useMemo(() => logs.filter((l) => l.level === 'error').map((l) => l.text), [logs])
  const stderrPreview = useMemo(
    () => (failed ? stderrLines.slice(-STDERR_PREVIEW_LINES) : []),
    [failed, stderrLines],
  )
  const reasons = useMemo(
    () => (failed ? diagnoseStartupFailure(envCheck, stderrLines) : []),
    [failed, envCheck, stderrLines],
  )

  // 任一态需要展示就保持 dialog 开着，关掉只在两个 flag 都熄灭时发生
  const isOpen = open || failed

  const handleRestart = async () => {
    setRestarting(true)
    try {
      if (isTauri) await restart()
      onRetry?.()
    } catch {
      // restart 内部已经 append 到 log，这里不再 toast
    } finally {
      setRestarting(false)
    }
  }

  const handleCopy = async () => {
    const ok = await copyLogs()
    setCopyResult(ok ? 'ok' : 'fail')
    setTimeout(() => setCopyResult('idle'), 2000)
  }

  const handleOpenLog = async () => {
    setLogError(null)
    try {
      await openBackendLog()
    } catch (error) {
      setLogError(
        typeof error === 'string'
          ? error
          : error instanceof Error
            ? error.message
            : '打开日志失败',
      )
    }
  }

  if (failed) {
    return (
      <Dialog open={isOpen}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2 text-red-600">
              <AlertTriangle className="w-5 h-5" />
              后端启动失败
            </DialogTitle>
          </DialogHeader>
          <div className="space-y-3 mt-2 text-sm">
            <p className="text-muted-foreground">
              {lastError || '后端在预计时间内未就绪。'}
            </p>
            {reasons.length > 0 ? (
              <div className="space-y-1.5">
                <p className="text-xs font-medium text-muted-foreground">可能的原因：</p>
                <ul className="list-disc list-inside space-y-1 pl-1">
                  {reasons.map((reason) => (
                    <li key={reason.key}>
                      <span className="font-medium">{reason.title}</span>
                      <span className="text-muted-foreground"> —— {reason.detail}</span>
                    </li>
                  ))}
                </ul>
              </div>
            ) : (
              <div className="text-xs text-muted-foreground space-y-1">
                <p>常见原因：</p>
                <ul className="list-disc list-inside space-y-0.5 pl-1">
                  <li>安装路径含中文 / 空格（PyInstaller 在这种路径下经常起不来）</li>
                  <li>没装 ffmpeg / 端口被占用 / 缺少 Edge WebView2</li>
                  <li>首次启动时 whisper 模型下载未完成</li>
                </ul>
              </div>
            )}
            {envCheck?.log_path && (
              <p className="text-xs text-muted-foreground break-all">
                日志位置：<span className="font-mono">{envCheck.log_path}</span>
              </p>
            )}
            {stderrPreview.length > 0 && (
              <div className="space-y-1">
                <p className="text-xs font-medium text-muted-foreground">
                  后端最近 {stderrPreview.length} 行错误日志
                  <span className="opacity-60">（完整日志请用「打开日志」）</span>:
                </p>
                <pre className="max-h-32 overflow-auto rounded bg-zinc-900 px-2 py-1.5 font-mono text-[11px] leading-snug text-red-200">
                  {stderrPreview.join('\n')}
                </pre>
              </div>
            )}
            {logError && (
              <p className="text-xs text-red-600">{logError}</p>
            )}
            <div className="flex flex-wrap gap-2 pt-2">
              <Button
                size="sm"
                onClick={handleRestart}
                disabled={restarting}
                className="gap-1.5"
              >
                {restarting ? (
                  <Loader2 className="w-4 h-4 animate-spin" />
                ) : (
                  <RotateCcw className="w-4 h-4" />
                )}
                {restarting ? '重启中…' : '重试'}
              </Button>
              {isTauri && (
                <Button size="sm" variant="outline" onClick={handleOpenLog} className="gap-1.5">
                  <FileText className="w-4 h-4" />
                  打开日志
                </Button>
              )}
              {isTauri && (
                <Button size="sm" variant="outline" onClick={handleCopy} className="gap-1.5">
                  <Clipboard className="w-4 h-4" />
                  {copyResult === 'ok'
                    ? '已复制 ✓'
                    : copyResult === 'fail'
                      ? '复制失败'
                      : '复制启动日志'}
                </Button>
              )}
            </div>
            <p className="text-xs text-muted-foreground pt-2">
              仍然无法解决？复制日志去&nbsp;
              <a
                href="https://github.com/leileistart/BiliNote-Optimized/issues"
                target="_blank"
                rel="noreferrer"
                className="text-blue-600 underline"
              >
                GitHub Issues
              </a>
              &nbsp;反馈。
            </p>
          </div>
        </DialogContent>
      </Dialog>
    )
  }

  // 默认加载态
  return (
    <Dialog open={isOpen}>
      <DialogContent className="text-center">
        <DialogHeader>
          <DialogTitle className="flex items-center justify-center gap-2">
            <Loader2 className="animate-spin w-5 h-5" />
            后端正在初始化中…
          </DialogTitle>
        </DialogHeader>
        <p className="text-muted-foreground mt-2">
          请稍候，系统正在启动后端服务。首次启动可能需要 10-30 秒解压依赖。
        </p>
      </DialogContent>
    </Dialog>
  )
}

export default BackendInitDialog
