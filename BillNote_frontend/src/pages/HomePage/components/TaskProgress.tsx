import { FC, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Button } from '@/components/ui/button.tsx'
import StepBar from '@/pages/HomePage/components/StepBar.tsx'
import { Task, TaskEvent } from '@/store/taskStore'
import { useTaskStore } from '@/store/taskStore'

const VIDEO_STEPS = [
  { label: '解析链接', key: 'PARSING' },
  { label: '下载音频', key: 'DOWNLOADING' },
  { label: '转写文字', key: 'TRANSCRIBING' },
  { label: '总结内容', key: 'SUMMARIZING' },
  { label: '保存完成', key: 'SUCCESS' },
]

/**
 * 图文没有视频下载 / 缩略图环节，纯音频也没有画面截图环节；
 * 按 media_type 换一套阶段文案，避免图文、播客任务出现「已下载视频 / 已生成缩略图」这类无意义阶段。
 */
const IMAGE_TEXT_STEPS = [
  { label: '解析链接', key: 'PARSING' },
  { label: '抓取图文', key: 'DOWNLOADING' },
  { label: '整理文字', key: 'TRANSCRIBING' },
  { label: '总结内容', key: 'SUMMARIZING' },
  { label: '保存完成', key: 'SUCCESS' },
]

const AUDIO_STEPS = [
  { label: '解析链接', key: 'PARSING' },
  { label: '获取音频', key: 'DOWNLOADING' },
  { label: '转写文字', key: 'TRANSCRIBING' },
  { label: '总结内容', key: 'SUMMARIZING' },
  { label: '保存完成', key: 'SUCCESS' },
]

const stepsForMedia = (mediaType?: string) =>
  mediaType === 'image_text'
    ? IMAGE_TEXT_STEPS
    : mediaType === 'audio'
      ? AUDIO_STEPS
      : VIDEO_STEPS

/** 后端状态 → 进度条步骤 key（PENDING/RUNNING 等未知状态归到第一步，保证一提交就点亮） */
const mapStatusToStepKey = (status: string): string => {
  switch (status) {
    case 'PENDING':
    case 'RUNNING':
    case 'PARSING':
      return 'PARSING'
    case 'DOWNLOADING':
      return 'DOWNLOADING'
    case 'TRANSCRIBING':
      return 'TRANSCRIBING'
    case 'SUMMARIZING':
    case 'SAVING':
      return 'SUMMARIZING'
    case 'SUCCESS':
      return 'SUCCESS'
    default:
      return 'PARSING'
  }
}

/** 事件级别 → 图标 + 文字颜色（浅色/深色主题都可读） */
const LEVEL_STYLE: Record<string, { icon: string; cls: string }> = {
  info: { icon: '○', cls: 'text-muted-foreground' },
  progress: { icon: '◐', cls: 'text-blue-600 dark:text-blue-400' },
  success: { icon: '✓', cls: 'text-green-600 dark:text-green-400' },
  warning: { icon: '⚠', cls: 'text-amber-600 dark:text-amber-400' },
  error: { icon: '✕', cls: 'text-red-600 dark:text-red-400' },
}

const formatTime = (ts?: string) => {
  if (!ts) return ''
  // 后端 ISO 形如 2026-09-09T17:02:11+08:00，只取时分秒
  const m = ts.match(/T(\d{2}:\d{2}:\d{2})/)
  return m ? m[1] : ts.slice(11, 19)
}

const isFinished = (status: string) => status === 'SUCCESS' || status === 'FAILED'

/** 把秒数说成人话：45 → "45 秒"，125 → "2 分 05 秒" */
const formatElapsed = (seconds: number) => {
  if (seconds < 60) return `${seconds} 秒`
  const m = Math.floor(seconds / 60)
  const s = seconds % 60
  return `${m} 分 ${s.toString().padStart(2, '0')} 秒`
}

const TaskProgress: FC<{ task: Task }> = ({ task }) => {
  const navigate = useNavigate()
  const retryTask = useTaskStore(state => state.retryTask)
  const [retrying, setRetrying] = useState(false)

  const events: TaskEvent[] = useMemo(() => task.events || [], [task.events])
  const running = !isFinished(task.status)
  const steps = useMemo(() => stepsForMedia(task.mediaType), [task.mediaType])

  // 样式 A：任务进行中自动展开日志，结束后自动收起；用户手动点过之后尊重用户选择
  const [showLog, setShowLog] = useState(running)
  const userToggled = useRef(false)
  useEffect(() => {
    if (!userToggled.current) setShowLog(running)
  }, [running])

  // 已等待时长：没有百分比可看时（比如干等 LLM 生成），至少告诉用户等了多久，
  // 免得以为卡死了。从第一条日志的时间戳算起，每秒刷新。
  const [elapsed, setElapsed] = useState(0)
  const startTs = events.length > 0 ? events[0].ts : null
  useEffect(() => {
    if (!running || !startTs) return
    const startTime = new Date(startTs).getTime()
    if (Number.isNaN(startTime)) return
    const timer = setInterval(() => {
      setElapsed(Math.max(0, Math.floor((Date.now() - startTime) / 1000)))
    }, 1000)
    return () => clearInterval(timer)
  }, [running, startTs])

  // "现在在干嘛"：取最后一条事件的中文文案（文案由后端统一维护，前端不做二次翻译）
  const latest = events.length > 0 ? events[events.length - 1] : null
  const currentText = latest?.message || {
    PENDING: '任务排队中，马上开始…',
    PARSING: '正在解析视频链接…',
    DOWNLOADING:
      task.mediaType === 'image_text'
        ? '正在抓取图文…'
        : task.mediaType === 'audio'
          ? '正在获取音频…'
          : '正在下载音频…',
    TRANSCRIBING: task.mediaType === 'image_text' ? '正在整理文字…' : '正在转录音频…',
    SUMMARIZING: '正在总结内容…',
    SAVING: '正在保存笔记…',
  }[task.status] || '正在处理…'

  const progress = task.progress ?? null

  const handleRetry = async () => {
    setRetrying(true)
    try {
      await retryTask(task.id)
    } finally {
      setRetrying(false)
    }
  }

  const toggleLog = () => {
    userToggled.current = true
    setShowLog(v => !v)
  }

  const failed = task.status === 'FAILED'
  // 小红书 Cookie 类错误：三段文案之外再给一个直达设置页的入口
  const cookieIssue =
    /cookie/i.test(
      `${task.code || ''} ${task.errorTitle || ''} ${task.errorDetail || ''} ${task.errorSuggestion || ''}`,
    ) && (task.platform === 'xiaohongshu' || task.mediaType === 'image_text')

  return (
    <div className="w-full max-w-xl space-y-3">
      <StepBar steps={steps} currentStep={mapStatusToStepKey(task.status)} />

      {/* 现在在做什么（一行）：文案 + 百分比 */}
      {running && (
        <div className="flex items-center gap-2 rounded-md border border-blue-200 bg-blue-50 px-3 py-2 text-sm text-blue-800 dark:border-blue-900 dark:bg-blue-950/40 dark:text-blue-200">
          <span className="h-3 w-3 flex-none animate-spin rounded-full border-2 border-blue-300 border-t-blue-600" />
          <span className="min-w-0 flex-1 truncate">{currentText}</span>
          {progress !== null ? (
            <span className="flex-none font-bold tabular-nums">{progress}%</span>
          ) : (
            elapsed > 0 && (
              <span className="flex-none tabular-nums opacity-80">已等待 {formatElapsed(elapsed)}</span>
            )
          )}
        </div>
      )}

      {/* 流式笔记预览：模型一边生成、这边一边显示，让用户知道它确实在干活 */}
      {running && task.streamText && (
        <div className="overflow-hidden rounded-md border border-green-200 bg-green-50 dark:border-green-900 dark:bg-green-950/30">
          <div className="flex items-center gap-2 border-b border-green-200 px-3 py-1.5 text-xs font-medium text-green-800 dark:border-green-900 dark:text-green-200">
            <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-green-600" />
            笔记正在生成，实时预览
          </div>
          <div className="max-h-64 overflow-y-auto px-3 py-2">
            <div className="whitespace-pre-wrap break-words text-xs leading-relaxed text-green-900 dark:text-green-100">
              {task.streamText}
              <span className="ml-0.5 inline-block h-3 w-1.5 animate-pulse bg-green-600 align-text-bottom" />
            </div>
          </div>
        </div>
      )}

      {/* 百分比进度条 */}
      {running && progress !== null && (
        <div className="h-1.5 w-full overflow-hidden rounded-full bg-muted">
          <div
            className="h-full rounded-full bg-blue-600 transition-all duration-500"
            style={{ width: `${progress}%` }}
          />
        </div>
      )}

      {/* 失败：一行中文说明 + 重试按钮（不展示原始堆栈，小白看不懂） */}
      {failed && (
        <div className="space-y-3">
          <div className="flex items-start gap-2 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800 dark:border-red-900 dark:bg-red-950/40 dark:text-red-200">
            <span className="flex-none">❌</span>
            <div className="min-w-0 flex-1">
              <p>
                <b>{task.errorTitle || '笔记生成失败'}</b>
                {task.errorDetail ? `：${task.errorDetail}` : ''}
              </p>
              {task.errorSuggestion && (
                <p className="mt-1 text-green-700 dark:text-green-400">
                  👉 {task.errorSuggestion}
                </p>
              )}
            </div>
          </div>
          <Button onClick={handleRetry} disabled={retrying} size="lg">
            {retrying ? '正在重试…' : '🔄 重试'}
          </Button>
          {cookieIssue && (
            <Button
              variant="outline"
              size="sm"
              onClick={() => navigate('/settings/download/xiaohongshu')}
            >
              去「设置 → 下载配置」填写小红书 Cookie
            </Button>
          )}
        </div>
      )}

      {/* 折叠式执行日志（样式 A：进行中自动展开、结束自动收起，可手动开关） */}
      <div className="overflow-hidden rounded-md border">
        <button
          onClick={toggleLog}
          className="flex w-full items-center justify-between bg-muted/60 px-3 py-2 text-xs font-medium hover:bg-muted"
        >
          <span>执行日志 {events.length > 0 && `(${events.length})`}</span>
          <span className="text-muted-foreground">{showLog ? '▼ 收起' : '▶ 展开'}</span>
        </button>

        {showLog && (
          <div className="max-h-52 overflow-y-auto bg-muted/30 px-3 py-2 font-mono text-[11px] leading-relaxed">
            {events.length === 0 ? (
              <p className="text-muted-foreground">还没有日志…</p>
            ) : (
              events.map((ev, i) => {
                const st = LEVEL_STYLE[ev.level] || LEVEL_STYLE.info
                return (
                  <div key={`${ev.ts}-${i}`} className="flex gap-2 py-0.5">
                    <span className="flex-none text-muted-foreground">
                      {formatTime(ev.ts)}
                    </span>
                    <span className={`flex-none ${st.cls}`}>{st.icon}</span>
                    <span className="min-w-0 flex-1 break-words">{ev.message}</span>
                  </div>
                )
              })
            )}
          </div>
        )}
      </div>
    </div>
  )
}

export default TaskProgress
