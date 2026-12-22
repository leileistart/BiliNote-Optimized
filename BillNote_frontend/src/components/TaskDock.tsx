import { FC, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Copy,
  FolderOpen,
  LibraryBig,
  ListChecks,
  Loader2,
  RotateCcw,
  X,
} from 'lucide-react'
import toast from 'react-hot-toast'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { cn } from '@/lib/utils'
import { useTaskStore, type Task } from '@/store/taskStore'
import { useWorkspaceStore } from '@/store/workspaceStore'
import type { WorkspaceTask } from '@/types/workspace'
import {
  STAGE_FLOW,
  STAGE_LABEL,
  getTaskStageView,
  secondsSince,
  stageActionText,
  stageOfPhase,
  type StageKey,
} from '@/lib/taskPhases'
import {
  STALL_THRESHOLD_SECONDS,
  formatElapsed,
  getFailureCopy,
  getStallState,
  isFailedStatus,
  isRunningStatus,
  type StallState,
} from '@/lib/taskFailure'
import { platformLabel } from '@/lib/workspace'
import { getResultPaths } from '@/lib/taskResult'
import { exportNoteToVault } from '@/services/knowledge'

/**
 * 全局任务坞（右下角悬浮）。
 *
 * 目标：不管用户停在工作台还是生成页，都能随时看到「正在跑什么、卡在哪一步、刚完成什么」，
 * 完成后就地给出闭环动作（查看笔记 / 结果目录 / 加入知识库 / 再来一条），
 * 失败则一键回到失败卡处理。
 *
 * 数据来源有两个：
 *  - taskStore：生成页提交的任务，带阶段 / 日志 / 失败原因 / 中间产物，信息最全；
 *  - workspaceStore：工作台（收件箱）提交的任务，只有服务端的阶段与进度，作为兜底合并。
 * 同一个任务 id 以 taskStore 为准，避免重复出现两条。
 */

/** 「刚完成」的展示窗口：超过这个时间就不再占用任务坞 */
const RECENT_FINISH_MS = 30 * 60 * 1000
const MAX_RUNNING = 4
const MAX_FINISHED = 2

type DockState = 'running' | 'success' | 'failed'

interface DockItem {
  id: string
  title: string
  platform: string
  mediaType?: string
  state: DockState
  stage: StageKey
  stageLabel: string
  stepIndex: number
  text: string
  progress: number | null
  elapsed: number | null
  stall: StallState | null
  failure: { stageLabel: string; what: string; why: string } | null
  finishedAt?: string | null
  documentId?: string
  localTask?: Task
  serverTask?: WorkspaceTask
}

/** 服务端任务的阶段只存在中文文案里，按关键词回推到四个加工阶段。 */
const guessStageFromText = (text?: string | null): StageKey => {
  const value = String(text || '')
  if (/转写|转录|字幕|语音/.test(value)) return 'transcribe'
  if (/总结|摘要|生成笔记|大纲/.test(value)) return 'summarize'
  if (/保存|出稿|写入/.test(value)) return 'render'
  if (/下载|解析|抓取|获取/.test(value)) return 'download'
  return 'download'
}

const buildLocalItem = (task: Task, now: number): DockItem => {
  const view = getTaskStageView(task)
  const running = isRunningStatus(task.status)
  const failed = isFailedStatus(task.status)
  const failure = getFailureCopy(task)
  const finishedAt = task.finishedAt || null

  return {
    id: task.id,
    title:
      task.audioMeta?.title ||
      (isFailedStatus(task.status) ? '这次生成没有完成' : '新笔记（待解析标题）'),
    platform: task.platform || task.formData?.platform || '',
    mediaType: task.mediaType,
    state: failed ? 'failed' : running ? 'running' : 'success',
    stage: view.stage,
    stageLabel: view.stageLabel,
    stepIndex: view.index,
    text: task.events?.length ? task.events[task.events.length - 1].message : view.text,
    progress: view.progress,
    elapsed: running
      ? secondsSince(task.createdAt, now)
      : finishedAt
        ? secondsSince(finishedAt, now)
        : null,
    stall: running ? getStallState(task, now) : null,
    failure: failed
      ? { stageLabel: failure.stageLabel, what: failure.what, why: failure.why }
      : null,
    finishedAt,
    localTask: task,
  }
}

const buildServerItem = (task: WorkspaceTask, now: number): DockItem => {
  const running = task.group === 'queued' || task.group === 'running'
  const failed = task.group === 'failed'
  const directStage = stageOfPhase(task.status)
  const stage: StageKey =
    directStage && directStage !== 'queued'
      ? directStage
      : guessStageFromText(`${task.stage || ''} ${task.message || ''}`)

  // 服务端任务没有 last_progress_at，用 updated_at 做心跳近似，阈值沿用失败卡同一套
  const heartbeat = task.updatedAt || task.createdAt
  const since = secondsSince(heartbeat, now)
  const threshold = STALL_THRESHOLD_SECONDS[stage] ?? 120
  const stall: StallState | null =
    running && since !== null && since > threshold
      ? { stage, stageLabel: STAGE_LABEL[stage], seconds: since, threshold, anchor: heartbeat }
      : null

  return {
    id: task.id,
    title: task.title || '未命名笔记',
    platform: task.platform,
    mediaType: task.mediaType,
    state: failed ? 'failed' : running ? 'running' : 'success',
    stage,
    stageLabel: STAGE_LABEL[stage],
    stepIndex: Math.max(0, STAGE_FLOW.indexOf(stage as any)),
    text: task.message || task.stage || stageActionText(stage, task.mediaType),
    progress: typeof task.progress === 'number' ? task.progress : null,
    elapsed: secondsSince(running ? task.createdAt : heartbeat, now),
    stall,
    failure: failed
      ? {
          stageLabel: STAGE_LABEL[stage],
          what: task.errorTitle || '任务没有生成成功',
          why: task.errorDetail || '后端没有返回更具体的原因',
        }
      : null,
    finishedAt: task.updatedAt || null,
    documentId: task.documentId,
    serverTask: task,
  }
}

/** 结果文件路径：后端固定写在 note_results 下，前端只做展示与复制，不臆造打开目录接口。 */
const dockResultPaths = (item: DockItem) =>
  getResultPaths(item.id, {
    hasTranscript: Boolean(item.localTask?.artifacts?.transcript),
    audioPath: item.localTask?.audioMeta?.file_path,
  })

const StageTrack: FC<{ current: StageKey }> = ({ current }) => {
  const index = current === 'unknown' ? 0 : Math.max(0, STAGE_FLOW.indexOf(current as any))
  return (
    <div className="flex items-center gap-1" aria-label="任务阶段">
      {STAGE_FLOW.map((stage, i) => (
        <span
          key={stage}
          className={cn(
            'rounded px-1.5 py-0.5 text-[10px] leading-4 transition-colors',
            i < index && 'bg-primary/10 text-primary',
            i === index && 'bg-primary text-primary-foreground',
            i > index && 'bg-muted text-muted-foreground'
          )}
        >
          {STAGE_LABEL[stage]}
        </span>
      ))}
    </div>
  )
}

const TaskDock: FC = () => {
  const navigate = useNavigate()
  const location = useLocation()
  const localTasks = useTaskStore(state => state.tasks)
  const setCurrentTask = useTaskStore(state => state.setCurrentTask)
  const retryTask = useTaskStore(state => state.retryTask)
  const workspaceTasks = useWorkspaceStore(state => state.tasks)

  const [now, setNow] = useState(() => Date.now())
  const [collapsed, setCollapsed] = useState(true)
  const [dismissed, setDismissed] = useState<Record<string, true>>({})
  const [pathItem, setPathItem] = useState<DockItem | null>(null)
  const [exportingId, setExportingId] = useState<string | null>(null)
  const prevLocalRunningRef = useRef<number | null>(null)

  const items = useMemo(() => {
    const localIds = new Set(localTasks.map(task => task.id))
    const local = localTasks
      .filter(task => {
        if (dismissed[task.id]) return false
        if (isRunningStatus(task.status)) return true
        // 只看「刚完成」：finishedAt 在窗口内（老任务没有 finishedAt 时按 createdAt 兜底）
        const stamp = task.finishedAt || task.createdAt
        const since = secondsSince(stamp, now)
        return (
          since !== null &&
          since * 1000 <= RECENT_FINISH_MS &&
          (isFailedStatus(task.status) || task.status === 'SUCCESS')
        )
      })
      .map(task => buildLocalItem(task, now))

    const serverOnly = workspaceTasks
      .filter(task => !localIds.has(task.id) && !dismissed[task.id])
      .filter(task => {
        if (task.group === 'queued' || task.group === 'running') return true
        if (task.group === 'canceled') return false
        const since = secondsSince(task.updatedAt || task.createdAt, now)
        return since !== null && since * 1000 <= RECENT_FINISH_MS
      })
      .map(task => buildServerItem(task, now))

    const all = [...local, ...serverOnly]
    const running = all
      .filter(item => item.state === 'running')
      .sort((a, b) => (b.localTask ? 1 : 0) - (a.localTask ? 1 : 0))
      .slice(0, MAX_RUNNING)
    const finished = all
      .filter(item => item.state !== 'running')
      .sort((a, b) => {
        const at = new Date(a.finishedAt || '').getTime() || 0
        const bt = new Date(b.finishedAt || '').getTime() || 0
        return bt - at
      })
      .slice(0, MAX_FINISHED)
    return [...running, ...finished]
  }, [localTasks, workspaceTasks, dismissed, now])

  const runningCount = items.filter(item => item.state === 'running').length
  const finishedCount = items.length - runningCount
  const localRunningCount = localTasks.filter(task => isRunningStatus(task.status)).length

  // 有任务在跑时每秒重算耗时 / 卡住判定；没有就停掉定时器，避免空转
  useEffect(() => {
    if (runningCount === 0 && items.length === 0) return
    const timer = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [runningCount, items.length])

  // 生成页本身已有完整进度，坞不再自动展开（只留角标），避免两处重复 + 遮挡；
  // 在工作台 / 笔记库等「看不到进度」的页面，自己提交的任务开始跑时自动展开。
  useEffect(() => {
    if (prevLocalRunningRef.current === null) {
      prevLocalRunningRef.current = localRunningCount
      return
    }
    if (localRunningCount > prevLocalRunningRef.current && location.pathname !== '/') {
      setCollapsed(false)
    }
    if (localRunningCount < prevLocalRunningRef.current) setCollapsed(true)
    prevLocalRunningRef.current = localRunningCount
  }, [localRunningCount, location.pathname])

  const openTask = useCallback(
    (item: DockItem) => {
      // 跳过去看详情时先把坞收起，别挡住失败卡 / 笔记正文
      setCollapsed(true)
      if (item.localTask) {
        setCurrentTask(item.id)
        navigate('/')
        return
      }
      if (item.state === 'success' && item.documentId) {
        navigate(`/library/${item.documentId}`)
        return
      }
      navigate('/queue')
    },
    [navigate, setCurrentTask]
  )

  const handleExport = async (item: DockItem) => {
    if (exportingId) return
    setExportingId(item.id)
    try {
      // 后端导出接口兼容 task_id，直接用任务 id 调用，不必先查文档 id
      const record = await exportNoteToVault(item.id)
      toast.success(record?.file_path ? `已加入知识库：${record.file_path}` : '已加入知识库')
    } catch (error: any) {
      toast.error(
        error?.msg || error?.message || '加入知识库失败，请先在「设置 → 知识库」配置存放路径'
      )
    } finally {
      setExportingId(null)
    }
  }

  const handleAgain = (item: DockItem) => {
    if (item.localTask) setCurrentTask(null)
    navigate('/')
  }

  const dismiss = (id: string) => setDismissed(prev => ({ ...prev, [id]: true }))

  const copyPath = async (path: string) => {
    try {
      await navigator.clipboard.writeText(path)
      toast.success('路径已复制')
    } catch {
      toast.error('复制失败，请手动选中路径复制')
    }
  }

  if (items.length === 0) return null

  return (
    <>
      <div className="pointer-events-none fixed inset-x-0 bottom-0 z-40 flex justify-end px-3 pb-[max(0.75rem,env(safe-area-inset-bottom))] sm:px-4 sm:pb-4">
        <div className="pointer-events-auto flex w-full max-w-[20rem] flex-col items-end gap-2">
          {collapsed ? (
            <button
              type="button"
              onClick={() => setCollapsed(false)}
              aria-label="展开任务坞"
              className="bg-popover/95 text-foreground hover:bg-accent border-border flex items-center gap-1.5 rounded-full border p-2.5 text-xs shadow-lg backdrop-blur sm:py-2 sm:pr-3 sm:pl-3"
            >
              {runningCount > 0 ? (
                <Loader2 className="text-primary h-4 w-4 animate-spin sm:h-3.5 sm:w-3.5" />
              ) : (
                <CheckCircle2 className="h-4 w-4 text-emerald-500 sm:h-3.5 sm:w-3.5" />
              )}
              {/* 小屏只留图标 + 数字，尽量不挡正文和按钮 */}
              <span className="text-[10px] tabular-nums sm:hidden">
                {runningCount > 0 ? runningCount : finishedCount}
              </span>
              <span className="hidden tabular-nums sm:inline">
                {runningCount > 0 ? `${runningCount} 个任务进行中` : `刚完成 ${finishedCount} 条`}
              </span>
              <ChevronUp className="text-muted-foreground hidden h-3.5 w-3.5 sm:block" />
            </button>
          ) : (
            <section
              aria-label="任务坞"
              className="bg-popover text-popover-foreground border-border w-full overflow-hidden rounded-xl border shadow-xl"
            >
              <header className="border-border flex items-center gap-2 border-b px-3 py-2">
                <ListChecks className="text-primary h-4 w-4 shrink-0" />
                <div className="min-w-0 flex-1">
                  <p className="text-sm font-semibold">任务坞</p>
                  <p className="text-muted-foreground text-[11px]">
                    {runningCount > 0 ? `${runningCount} 个进行中` : '暂无进行中的任务'}
                    {finishedCount > 0 ? ` · ${finishedCount} 条刚完成` : ''}
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => setCollapsed(true)}
                  aria-label="收起任务坞"
                  className="text-muted-foreground hover:bg-accent hover:text-foreground rounded p-1"
                >
                  <ChevronDown className="h-4 w-4" />
                </button>
              </header>

              <div className="max-h-[min(55vh,22rem)] space-y-2 overflow-y-auto p-2">
                {items.map(item => (
                  <article
                    key={item.id}
                    className={cn(
                      'rounded-lg border p-2.5',
                      item.state === 'failed'
                        ? 'border-red-200 bg-red-50/60 dark:border-red-900 dark:bg-red-950/30'
                        : item.state === 'success'
                          ? 'border-emerald-200 bg-emerald-50/50 dark:border-emerald-900 dark:bg-emerald-950/20'
                          : 'border-border bg-background'
                    )}
                  >
                    <div className="flex items-start gap-2">
                      <div className="min-w-0 flex-1">
                        <p className="line-clamp-1 text-[13px] font-medium" title={item.title}>
                          {item.title}
                        </p>
                        <p className="text-muted-foreground mt-0.5 flex items-center gap-1 text-[11px]">
                          <span>{platformLabel(item.platform)}</span>
                          <span aria-hidden>·</span>
                          <span className="tabular-nums">
                            {item.state === 'running'
                              ? item.elapsed !== null
                                ? `已用 ${formatElapsed(item.elapsed)}`
                                : '刚开始'
                              : item.state === 'success'
                                ? '已完成'
                                : '未完成'}
                          </span>
                        </p>
                      </div>
                      <button
                        type="button"
                        onClick={() => dismiss(item.id)}
                        aria-label="从任务坞移除"
                        className="text-muted-foreground hover:bg-accent hover:text-foreground shrink-0 rounded p-0.5"
                      >
                        <X className="h-3.5 w-3.5" />
                      </button>
                    </div>

                    {item.state === 'running' && (
                      <div className="mt-2 space-y-1.5">
                        <StageTrack current={item.stage} />
                        <div className="flex items-center gap-2 text-[11px]">
                          <span className="text-muted-foreground min-w-0 flex-1 truncate">
                            {item.text}
                          </span>
                          {item.progress !== null && (
                            <span className="shrink-0 font-semibold tabular-nums">
                              {item.progress}%
                            </span>
                          )}
                        </div>
                        <div className="bg-muted h-1 w-full overflow-hidden rounded-full">
                          {item.progress !== null ? (
                            <div
                              className="bg-primary h-full rounded-full transition-all duration-500"
                              style={{ width: `${item.progress}%` }}
                            />
                          ) : (
                            <div className="bg-primary/60 h-full w-1/3 animate-pulse rounded-full" />
                          )}
                        </div>
                        {item.stall && (
                          <p className="flex items-start gap-1 text-[11px] text-amber-600 dark:text-amber-400">
                            <AlertTriangle className="mt-0.5 h-3 w-3 shrink-0" />
                            <span>
                              卡在「{item.stall.stageLabel}」，已{' '}
                              {formatElapsed(item.stall.seconds)} 无进展
                            </span>
                          </p>
                        )}
                        <button
                          type="button"
                          onClick={() => openTask(item)}
                          className="text-primary inline-flex items-center gap-1 text-[11px] font-medium hover:underline"
                        >
                          查看进度
                          <ArrowRight className="h-3 w-3" />
                        </button>
                      </div>
                    )}

                    {item.state === 'success' && (
                      <div className="mt-2 space-y-2">
                        <p className="text-[11px] text-emerald-700 dark:text-emerald-300">
                          笔记已生成，可以继续下一步
                        </p>
                        <div className="flex flex-wrap gap-1.5">
                          <Button
                            size="sm"
                            className="h-7 px-2 text-xs"
                            onClick={() => openTask(item)}
                          >
                            查看笔记
                          </Button>
                          <Button
                            size="sm"
                            variant="outline"
                            className="h-7 px-2 text-xs"
                            onClick={() => setPathItem(item)}
                          >
                            <FolderOpen className="h-3.5 w-3.5" />
                            结果目录
                          </Button>
                          <Button
                            size="sm"
                            variant="outline"
                            className="h-7 px-2 text-xs"
                            disabled={exportingId === item.id}
                            onClick={() => handleExport(item)}
                          >
                            <LibraryBig className="h-3.5 w-3.5" />
                            {exportingId === item.id ? '加入中…' : '加入知识库'}
                          </Button>
                          <Button
                            size="sm"
                            variant="ghost"
                            className="h-7 px-2 text-xs"
                            onClick={() => handleAgain(item)}
                          >
                            <RotateCcw className="h-3.5 w-3.5" />
                            再来一条
                          </Button>
                        </div>
                      </div>
                    )}

                    {item.state === 'failed' && (
                      <div className="mt-2 space-y-1.5">
                        <p className="text-[11px] font-medium text-red-700 dark:text-red-300">
                          卡在「{item.failure?.stageLabel || item.stageLabel}」阶段
                        </p>
                        <p className="line-clamp-2 text-[11px] text-red-700/90 dark:text-red-200/90">
                          {item.failure?.what}
                          {item.failure?.why ? `：${item.failure.why}` : ''}
                        </p>
                        <div className="flex flex-wrap gap-1.5">
                          <Button
                            size="sm"
                            className="h-7 px-2 text-xs"
                            onClick={() => openTask(item)}
                          >
                            展开失败卡
                          </Button>
                          <Button
                            size="sm"
                            variant="outline"
                            className="h-7 px-2 text-xs"
                            onClick={() => {
                              if (item.localTask) {
                                void retryTask(item.id)
                              } else {
                                navigate('/queue')
                              }
                            }}
                          >
                            <RotateCcw className="h-3.5 w-3.5" />
                            重试
                          </Button>
                        </div>
                      </div>
                    )}
                  </article>
                ))}
              </div>
            </section>
          )}
        </div>
      </div>

      {/* 结果目录：后端没有「打开目录」接口，这里给出真实路径并支持复制，不硬造接口 */}
      <Dialog open={!!pathItem} onOpenChange={open => !open && setPathItem(null)}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>结果所在目录</DialogTitle>
            <DialogDescription>
              浏览器不能直接打开服务器目录，下面是这条笔记的真实文件路径（相对于后端工作目录），可复制后自行打开。
            </DialogDescription>
          </DialogHeader>
          {pathItem && (
            <div className="space-y-2">
              {dockResultPaths(pathItem).map(item => (
                <div
                  key={item.path}
                  className="bg-muted/50 border-border flex items-center gap-2 rounded-md border px-2 py-1.5"
                >
                  <span className="text-muted-foreground shrink-0 text-[11px]">{item.label}</span>
                  <code className="min-w-0 flex-1 truncate font-mono text-[11px]" title={item.path}>
                    {item.path}
                  </code>
                  <button
                    type="button"
                    onClick={() => copyPath(item.path)}
                    className="text-muted-foreground hover:text-foreground shrink-0 rounded p-1"
                    aria-label={`复制${item.label}路径`}
                  >
                    <Copy className="h-3.5 w-3.5" />
                  </button>
                </div>
              ))}
            </div>
          )}
          <DialogFooter>
            <Button size="sm" variant="outline" onClick={() => setPathItem(null)}>
              关闭
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )
}

export default TaskDock
