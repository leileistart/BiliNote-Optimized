import { FC, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Button } from '@/components/ui/button.tsx'
import StepBar from '@/pages/HomePage/components/StepBar.tsx'
import { Task, TaskEvent } from '@/store/taskStore'
import { useTaskStore } from '@/store/taskStore'
import {
  FAILURE_STAGE_LABEL,
  formatElapsed,
  getFailureCopy,
  getResumeAction,
  getStallState,
  isFailedStatus,
  isRunningStatus,
  listRetainedArtifacts,
} from '@/lib/taskFailure'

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
  mediaType === 'images'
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

/** 失败卡分区标题 */
const SectionLabel: FC<{ children: React.ReactNode }> = ({ children }) => (
  <p className="text-[11px] font-semibold tracking-wide text-red-700/70 dark:text-red-300/70">
    {children}
  </p>
)

const TaskProgress: FC<{ task: Task }> = ({ task }) => {
  const navigate = useNavigate()
  const retryTask = useTaskStore(state => state.retryTask)
  // 两个按钮共用同一个进行中状态，避免「继续」和「从头重来」被连续点击
  const [action, setAction] = useState<null | 'resume' | 'restart'>(null)

  const events: TaskEvent[] = useMemo(() => task.events || [], [task.events])
  const running = isRunningStatus(task.status)
  const failed = isFailedStatus(task.status)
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

  // 卡住检测需要每秒重算一次；只在任务进行中挂定时器，结束后不空转。
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (!running) return
    const timer = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [running])

  const stall = useMemo(() => getStallState(task, now), [task, now])
  // 「继续等」只压掉当前这段停滞的提示；心跳恢复后再次停滞会重新出现
  const [dismissedStallAnchor, setDismissedStallAnchor] = useState<string | null>(null)
  const showStall = Boolean(stall && stall.anchor !== dismissedStallAnchor)

  // 切换任务时清掉上一张卡的按钮 / 「继续等」状态，避免串到另一个任务上
  useEffect(() => {
    setAction(null)
    setDismissedStallAnchor(null)
  }, [task.id])

  // "现在在干嘛"：取最后一条事件的中文文案（文案由后端统一维护，前端不做二次翻译）
  const latest = events.length > 0 ? events[events.length - 1] : null
  const currentText =
    latest?.message ||
    (
      {
        PENDING: '任务排队中，马上开始…',
        PARSING: '正在解析视频链接…',
        DOWNLOADING:
          task.mediaType === 'images'
            ? '正在抓取图文…'
            : task.mediaType === 'audio'
              ? '正在获取音频…'
              : '正在下载音频…',
        TRANSCRIBING: task.mediaType === 'images' ? '正在整理文字…' : '正在转录音频…',
        SUMMARIZING: '正在总结内容…',
        SAVING: '正在保存笔记…',
      } as Record<string, string>
    )[task.status] || '正在处理…'

  const progress = task.progress ?? null

  // 失败卡：卡在哪一步。优先用后端 phase，其次用最后一条业务日志的阶段。
  const lastBusinessPhase = useMemo(() => {
    for (let i = events.length - 1; i >= 0; i -= 1) {
      const phase = events[i]?.phase
      if (
        phase &&
        !['SUCCESS', 'FAILED', 'INTERRUPTED', 'CANCELLED'].includes(String(phase).toUpperCase())
      ) {
        return phase
      }
    }
    return null
  }, [events])

  const failure = useMemo(() => getFailureCopy(task), [task])
  const retained = useMemo(() => listRetainedArtifacts(task.artifacts), [task.artifacts])
  const resume = getResumeAction(task.artifacts)

  const stepKey = failed
    ? {
        queued: 'PARSING',
        download: 'DOWNLOADING',
        transcribe: 'TRANSCRIBING',
        summarize: 'SUMMARIZING',
        render: 'SAVING',
        unknown: 'PARSING',
      }[failure.stage]
    : mapStatusToStepKey(task.failedPhase || lastBusinessPhase || task.status)

  const handleRetry = async (kind: 'resume' | 'restart') => {
    if (action) return
    setAction(kind)
    try {
      await retryTask(
        task.id,
        kind === 'restart' ? { fresh: true } : { forceCpu: resume.forceCpu, fresh: false }
      )
    } finally {
      setAction(null)
    }
  }

  const toggleLog = () => {
    userToggled.current = true
    setShowLog(v => !v)
  }

  // 小红书 Cookie 类错误：三段文案之外再给一个直达设置页的入口
  const cookieIssue =
    /cookie/i.test(
      `${task.code || ''} ${task.errorTitle || ''} ${task.errorDetail || ''} ${task.errorSuggestion || ''}`,
    ) && (task.platform === 'xiaohongshu' || task.mediaType === 'images')

  return (
    <div className="w-full max-w-xl space-y-3">
      <StepBar steps={steps} currentStep={stepKey} />

      {/* 轮询失败：网络抖动 / 后端重启时不要标成 FAILED，只提示状态未知并继续重连 */}
      {running && task.connectionLost && (
        <div
          role="status"
          aria-live="polite"
          className="flex items-center gap-2 rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-800 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-200"
        >
          <span className="h-3 w-3 flex-none animate-spin rounded-full border-2 border-amber-300 border-t-amber-600" />
          <span className="min-w-0 flex-1">状态未知，正在重试连接…（第 {task.pollFailures || 1} 次）</span>
        </div>
      )}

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

      {/* 卡住提示：说清卡在哪一步，并给出「继续等 / 用 CPU 继续 / 从头重来」 */}
      {running && showStall && stall && (
        <div
          role="status"
          aria-live="polite"
          className="space-y-2 rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-900 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-100"
        >
          <p>
            <b>疑似卡在「{FAILURE_STAGE_LABEL[stall.stage]}」阶段</b>
            ：已经 {formatElapsed(stall.seconds)} 没有新进展（超过 {stall.threshold} 秒阈值）。
          </p>
          <p className="text-xs text-amber-800/80 dark:text-amber-200/80">
            可能仍在慢慢处理，也可能是网络或模型接口卡住了。可以继续等一会儿，或换 CPU 继续。
          </p>
          <div className="flex flex-wrap items-center gap-1.5">
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => setDismissedStallAnchor(stall.anchor)}
            >
              继续等
            </Button>
            <Button
              type="button"
              size="sm"
              disabled={Boolean(action)}
              onClick={() => handleRetry('resume')}
            >
              {action === 'resume' ? '正在继续…' : resume.label}
            </Button>
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={Boolean(action)}
              onClick={() => handleRetry('restart')}
            >
              {action === 'restart' ? '正在重来…' : '从头重来'}
            </Button>
          </div>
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

      {/* 失败卡：卡在哪一步 / 发生了什么 / 为什么 / 已经保留了什么 + 主次按钮 */}
      {failed && (
        <div className="space-y-3 rounded-lg border border-red-200 bg-red-50/70 p-3 text-sm text-red-900 dark:border-red-900 dark:bg-red-950/30 dark:text-red-100">
          <div className="flex items-start gap-2">
            <span className="flex-none">❌</span>
            <div className="min-w-0 flex-1">
              <p className="font-semibold">
                {task.status === 'INTERRUPTED' ? '任务被中断，没有拿到结果' : '这条笔记没有生成成功'}
              </p>
              {task.status === 'INTERRUPTED' && (
                <p className="mt-0.5 text-xs text-red-800/80 dark:text-red-200/80">
                  后端状态为成功但结果文件缺失 / 损坏，可以复用已产出的内容继续。
                </p>
              )}
            </div>
          </div>

          <div className="space-y-1">
            <SectionLabel>卡在哪一步</SectionLabel>
            <p>
              <b>「{failure.stageLabel}」阶段</b>
              {failure.code && (
                <span className="ml-2 rounded bg-red-100 px-1.5 py-0.5 font-mono text-[10px] text-red-700 dark:bg-red-950 dark:text-red-300">
                  {failure.code}
                </span>
              )}
            </p>
          </div>

          <div className="space-y-1">
            <SectionLabel>发生了什么</SectionLabel>
            <p className="break-words">{failure.what}</p>
          </div>

          <div className="space-y-1">
            <SectionLabel>为什么</SectionLabel>
            <p className="break-words text-red-800 dark:text-red-200">{failure.why}</p>
          </div>

          <div className="space-y-1">
            <SectionLabel>已经保留了什么</SectionLabel>
            {retained.length > 0 ? (
              <div className="flex flex-wrap gap-1">
                {retained.map(item => (
                  <span
                    key={item.key}
                    className="rounded border border-green-300 bg-green-50 px-1.5 py-0.5 text-[11px] text-green-800 dark:border-green-800 dark:bg-green-950/40 dark:text-green-200"
                  >
                    ✓ {item.label}
                  </span>
                ))}
              </div>
            ) : (
              <p className="text-red-800/80 dark:text-red-200/80">
                没有可复用的中间产物，需要从上一步重新开始。
              </p>
            )}
          </div>

          {failure.hint && (
            <p className="border-t border-red-200 pt-2 text-xs text-green-700 dark:border-red-900 dark:text-green-400">
              👉 {failure.hint}
            </p>
          )}

          {/* 主按钮：能复用转写 / 音频就复用；不能复用时退化为「用 CPU 继续重试」 */}
          <div className="flex flex-wrap items-center gap-2">
            <Button
              type="button"
              size="lg"
              disabled={Boolean(action)}
              onClick={() => handleRetry('resume')}
            >
              {action === 'resume' ? '正在继续…' : resume.label}
            </Button>
            <Button
              type="button"
              variant="outline"
              size="lg"
              disabled={Boolean(action)}
              onClick={() => handleRetry('restart')}
            >
              {action === 'restart' ? '正在重来…' : '从头重来'}
            </Button>
          </div>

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
