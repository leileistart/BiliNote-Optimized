import { FC, useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import {
  ArrowRight,
  BookOpen,
  CircleSlash,
  Clock,
  Eye,
  Loader2,
  RefreshCw,
  RotateCcw,
} from 'lucide-react'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { useWorkspaceStore } from '@/store/workspaceStore'
import { useWorkspacePolling } from '@/hooks/useWorkspace'
import { formatDateTime, isActiveGroup, stageLabel } from '@/lib/workspace'
import {
  noteDepthLabel,
  noteStyleTypeLabel,
  resolveNoteStyleMeta,
} from '@/constant/note.ts'
import type { WorkspaceTask } from '@/types/workspace'
import {
  EmptyState,
  PageShell,
  PlatformBadge,
  ProgressBar,
  SectionTitle,
  StatusBadge,
} from './components/shared'

const QueueColumn: FC<{
  title: string
  hint: string
  tasks: WorkspaceTask[]
  onCancel: (id: string) => void
  onRetry: (id: string) => void
  onDetail: (id: string) => void
  onOpenNote: (documentId: string) => void
  emptyText: string
}> = ({ title, hint, tasks, onCancel, onRetry, onDetail, onOpenNote, emptyText }) => (
  <section className="bg-muted/30 flex min-h-0 flex-col rounded-xl border border-border">
    <div className="flex items-center justify-between border-b border-border px-3 py-2">
      <SectionTitle title={title} count={tasks.length} />
      <span className="text-muted-foreground text-[11px]">{hint}</span>
    </div>
    <div className="space-y-2 p-2.5">
      {tasks.length === 0 ? (
        <p className="text-muted-foreground px-2 py-8 text-center text-xs">{emptyText}</p>
      ) : (
        tasks.map(task => {
          const chapterTotal = task.chapters?.[0]?.total || task.chapters?.length || 0
          const currentChapter = task.chapters?.[task.chapters.length - 1]
          return (
            <article
              key={task.id}
              className="bg-background rounded-lg border border-border p-3 shadow-xs"
            >
              <div className="flex items-center gap-1.5">
                <PlatformBadge platform={task.platform} />
                <StatusBadge group={task.group} text={stageLabel(task.status, task.sub)} />
                <span className="text-muted-foreground ml-auto shrink-0 text-[10px]">
                  {formatDateTime(task.createdAt)}
                </span>
              </div>

              <h3 className="mt-2 line-clamp-2 text-sm font-medium">{task.title}</h3>

              {isActiveGroup(task.group) && (
                <>
                  <div className="mt-2 flex items-center justify-between text-[11px]">
                    <span className="text-muted-foreground truncate">
                      {task.message || task.stage || stageLabel(task.status, task.sub)}
                    </span>
                    <span className="ml-2 shrink-0 tabular-nums">
                      {typeof task.progress === 'number' ? `${task.progress}%` : '—'}
                    </span>
                  </div>
                  <ProgressBar className="mt-1.5" value={task.progress} />
                </>
              )}

              {/* 长视频：后端返回章节进度时展示 */}
              {chapterTotal > 0 && (
                <div className="bg-muted/60 mt-2 rounded-md px-2 py-1.5 text-[11px]">
                  <div className="flex items-center justify-between">
                    <span className="text-muted-foreground">章节进度</span>
                    <span className="tabular-nums">
                      第 {currentChapter?.index || 1}/{chapterTotal} 章
                    </span>
                  </div>
                  {currentChapter?.title && (
                    <p className="text-muted-foreground mt-0.5 truncate">{currentChapter.title}</p>
                  )}
                  {typeof currentChapter?.progress === 'number' && (
                    <ProgressBar className="mt-1 h-1" value={currentChapter.progress} />
                  )}
                </div>
              )}

              {task.group === 'failed' && (
                <p className="mt-2 line-clamp-2 text-[11px] text-red-600 dark:text-red-400">
                  {task.errorTitle || '生成失败'}
                  {task.errorDetail ? `：${task.errorDetail}` : ''}
                </p>
              )}

              <div className="mt-2.5 flex items-center gap-1.5">
                <Button size="sm" variant="outline" className="h-7 px-2" onClick={() => onDetail(task.id)}>
                  <Eye className="h-3.5 w-3.5" />
                  详情
                </Button>
                {isActiveGroup(task.group) && (
                  <Button
                    size="sm"
                    variant="ghost"
                    className="h-7 px-2 text-red-600 hover:text-red-700 dark:text-red-400"
                    onClick={() => onCancel(task.id)}
                  >
                    <CircleSlash className="h-3.5 w-3.5" />
                    取消
                  </Button>
                )}
                {(task.group === 'failed' || task.group === 'canceled') && (
                  <Button size="sm" variant="outline" className="h-7 px-2" onClick={() => onRetry(task.id)}>
                    <RotateCcw className="h-3.5 w-3.5" />
                    重试
                  </Button>
                )}
                {task.group === 'success' && task.documentId && (
                  <Button
                    size="sm"
                    variant="ghost"
                    className="h-7 px-2"
                    onClick={() => onOpenNote(task.documentId!)}
                  >
                    <BookOpen className="h-3.5 w-3.5" />
                    笔记
                  </Button>
                )}
              </div>
            </article>
          )
        })
      )}
    </div>
  </section>
)

const QueuePage: FC = () => {
  const navigate = useNavigate()
  const tasks = useWorkspaceStore(state => state.tasks)
  const tasksLoading = useWorkspaceStore(state => state.tasksLoading)
  const taskError = useWorkspaceStore(state => state.taskError)
  const refreshTasks = useWorkspaceStore(state => state.refreshTasks)
  const refreshActiveTasks = useWorkspaceStore(state => state.refreshActiveTasks)
  const cancelTask = useWorkspaceStore(state => state.cancelTask)
  const retryTask = useWorkspaceStore(state => state.retryTask)
  const [detailId, setDetailId] = useState<string | null>(null)

  useWorkspacePolling(3000)

  useEffect(() => {
    refreshTasks({ page: 1, pageSize: 50, keyword: undefined, platform: undefined, status: undefined })
  }, [refreshTasks])

  const detailTask = tasks.find(task => task.id === detailId) || null
  const detailStyleMeta = detailTask
    ? resolveNoteStyleMeta(detailTask.formData || {})
    : null

  const { queued, running, finished } = useMemo(() => {
    const byCreatedDesc = (a: WorkspaceTask, b: WorkspaceTask) =>
      new Date(b.createdAt).getTime() - new Date(a.createdAt).getTime()
    return {
      queued: tasks.filter(task => task.group === 'queued').sort(byCreatedDesc),
      running: tasks.filter(task => task.group === 'running').sort(byCreatedDesc),
      finished: tasks
        .filter(task => ['success', 'failed', 'canceled'].includes(task.group))
        .sort((a, b) =>
          new Date(b.updatedAt || b.createdAt).getTime() - new Date(a.updatedAt || a.createdAt).getTime(),
        )
        .slice(0, 12),
    }
  }, [tasks])

  return (
    <PageShell
      title="处理队列"
      description="排队、进行中与最近完成的任务；有活跃任务时每 3 秒自动刷新阶段和进度。"
      actions={
        <>
          <span className="text-muted-foreground hidden items-center gap-1 text-[11px] sm:flex">
            <Clock className="h-3 w-3" />
            自动刷新
          </span>
          <Button
            variant="outline"
            size="sm"
            onClick={() => {
              refreshTasks({ page: 1 })
              refreshActiveTasks()
            }}
            disabled={tasksLoading}
          >
            {tasksLoading ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <RefreshCw className="h-4 w-4" />
            )}
            刷新
          </Button>
        </>
      }
    >
      {taskError && tasks.length === 0 ? (
        <EmptyState title="暂时读不到任务" description={taskError} />
      ) : (
        <div className="grid grid-cols-1 gap-3 lg:grid-cols-3">
          <QueueColumn
            title="排队中"
            hint="等待执行"
            tasks={queued}
            emptyText="队列为空"
            onCancel={cancelTask}
            onRetry={retryTask}
            onDetail={setDetailId}
            onOpenNote={documentId => navigate(`/library/${documentId}`)}
          />
          <QueueColumn
            title="进行中"
            hint="阶段 / 进度"
            tasks={running}
            emptyText="没有正在处理的任务"
            onCancel={cancelTask}
            onRetry={retryTask}
            onDetail={setDetailId}
            onOpenNote={documentId => navigate(`/library/${documentId}`)}
          />
          <QueueColumn
            title="最近完成"
            hint="成功 / 失败"
            tasks={finished}
            emptyText="还没有完成记录"
            onCancel={cancelTask}
            onRetry={retryTask}
            onDetail={setDetailId}
            onOpenNote={documentId => navigate(`/library/${documentId}`)}
          />
        </div>
      )}

      <Dialog open={Boolean(detailId)} onOpenChange={open => !open && setDetailId(null)}>
        <DialogContent className="max-h-[80vh] max-w-2xl overflow-y-auto">
          <DialogHeader>
            <DialogTitle>{detailTask?.title || '任务详情'}</DialogTitle>
            <DialogDescription>
              {detailTask ? `${detailTask.id}` : '任务可能已被删除'}
            </DialogDescription>
          </DialogHeader>

          {detailTask && (
            <div className="space-y-4 text-sm">
              <div className="grid grid-cols-2 gap-2 text-xs sm:grid-cols-4">
                <div>
                  <p className="text-muted-foreground">平台</p>
                  <PlatformBadge platform={detailTask.platform} />
                </div>
                <div>
                  <p className="text-muted-foreground">状态</p>
                  <StatusBadge group={detailTask.group} />
                </div>
                <div>
                  <p className="text-muted-foreground">阶段</p>
                  <p>{detailTask.stage || stageLabel(detailTask.status, detailTask.sub)}</p>
                </div>
                <div>
                  <p className="text-muted-foreground">进度</p>
                  <p className="tabular-nums">
                    {typeof detailTask.progress === 'number' ? `${detailTask.progress}%` : '—'}
                  </p>
                </div>
                <div>
                  <p className="text-muted-foreground">笔记类型</p>
                  <p>{detailStyleMeta?.explicit ? noteStyleTypeLabel(detailStyleMeta.noteStyleType) : '—'}</p>
                </div>
                <div>
                  <p className="text-muted-foreground">笔记深度</p>
                  <p>{detailStyleMeta?.explicit ? noteDepthLabel(detailStyleMeta.noteDepth) : '—'}</p>
                </div>
                <div>
                  <p className="text-muted-foreground">创建时间</p>
                  <p>{formatDateTime(detailTask.createdAt)}</p>
                </div>
                <div>
                  <p className="text-muted-foreground">更新时间</p>
                  <p>{formatDateTime(detailTask.updatedAt || detailTask.createdAt)}</p>
                </div>
              </div>

              {detailTask.chapters && detailTask.chapters.length > 0 && (
                <div>
                  <p className="mb-1 text-xs font-medium">章节进度</p>
                  <div className="space-y-1">
                    {detailTask.chapters.map((chapter, index) => (
                      <div
                        key={`${chapter.index}-${index}`}
                        className="bg-muted/50 flex items-center gap-2 rounded px-2 py-1 text-xs"
                      >
                        <span className="tabular-nums">第 {chapter.index} 章</span>
                        <span className="text-muted-foreground min-w-0 flex-1 truncate">
                          {chapter.title || ''}
                        </span>
                        <span className="tabular-nums">
                          {typeof chapter.progress === 'number' ? `${chapter.progress}%` : chapter.status || ''}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {detailTask.group === 'failed' && (
                <div className="rounded-md border border-red-200 bg-red-50 p-3 text-xs text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300">
                  <p className="font-medium">{detailTask.errorTitle || '生成失败'}</p>
                  {detailTask.errorDetail && <p className="mt-1">{detailTask.errorDetail}</p>}
                  {detailTask.errorSuggestion && (
                    <p className="mt-1 text-green-700 dark:text-green-400">
                      建议：{detailTask.errorSuggestion}
                    </p>
                  )}
                </div>
              )}

              {detailTask.events && detailTask.events.length > 0 && (
                <div>
                  <p className="mb-1 text-xs font-medium">执行日志（{detailTask.events.length}）</p>
                  <div className="bg-muted/40 max-h-48 overflow-y-auto rounded p-2 font-mono text-[11px] leading-relaxed">
                    {detailTask.events.map((event, index) => (
                      <div key={`${event.ts}-${index}`} className="flex gap-2 py-0.5">
                        <span className="text-muted-foreground shrink-0">
                          {event.ts ? formatDateTime(event.ts).split(' ').pop() : '--:--'}
                        </span>
                        <span className="break-words">{event.message}</span>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              <div className="flex flex-wrap items-center gap-2 border-t border-border pt-3">
                {isActiveGroup(detailTask.group) && (
                  <Button size="sm" variant="destructive" onClick={() => cancelTask(detailTask.id)}>
                    取消任务
                  </Button>
                )}
                {(detailTask.group === 'failed' || detailTask.group === 'canceled') && (
                  <Button size="sm" onClick={() => retryTask(detailTask.id)}>
                    <RotateCcw className="h-4 w-4" />
                    重试
                  </Button>
                )}
                {detailTask.group === 'success' && detailTask.documentId && (
                  <Button size="sm" onClick={() => navigate(`/library/${detailTask.documentId}`)}>
                    <ArrowRight className="h-4 w-4" />
                    打开笔记
                  </Button>
                )}
                {detailTask.group === 'success' && !detailTask.documentId && (
                  <span className="text-muted-foreground text-xs">
                    任务已完成，可在「笔记库」查看生成的笔记
                  </span>
                )}
              </div>
            </div>
          )}
        </DialogContent>
      </Dialog>
    </PageShell>
  )
}

export default QueuePage
