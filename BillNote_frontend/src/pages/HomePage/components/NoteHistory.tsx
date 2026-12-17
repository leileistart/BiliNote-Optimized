import { FC, useEffect, useMemo, useRef, useState, type MouseEvent as ReactMouseEvent } from 'react'
import Fuse from 'fuse.js'
import { Inbox, Loader2, MoreHorizontal, Pencil, RotateCcw, Search, Trash2, X } from 'lucide-react'

import { useTaskStore, type Task, type TaskStatus } from '@/store/taskStore'
import { videoPlatforms } from '@/constant/note.ts'
import { cn } from '@/lib/utils.ts'
import {
  formatElapsed,
  getFailureSummary,
  getStallState,
  getTaskStatusMeta,
  isFailedStatus,
  isRunningStatus,
  type TaskTone,
} from '@/lib/taskFailure'
import { Button } from '@/components/ui/button.tsx'
import { Input } from '@/components/ui/input.tsx'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog.tsx'

interface NoteHistoryProps {
  onSelect: (taskId: string) => void
  selectedId: string | null
}

type StatusFilter = 'all' | 'running' | 'success' | 'failed'
type DateGroupKey = 'today' | 'yesterday' | 'earlier'

const FILTERS: Array<{ key: StatusFilter; label: string }> = [
  { key: 'all', label: '全部' },
  { key: 'running', label: '进行中' },
  { key: 'success', label: '已完成' },
  { key: 'failed', label: '失败' },
]

const DATE_GROUPS: Array<{ key: DateGroupKey; label: string }> = [
  { key: 'today', label: '今天' },
  { key: 'yesterday', label: '昨天' },
  { key: 'earlier', label: '更早' },
]

const TONE_PILL: Record<TaskTone, string> = {
  running:
    'border-blue-500/30 bg-blue-500/10 text-blue-700 dark:border-blue-400/30 dark:bg-blue-400/10 dark:text-blue-300',
  success:
    'border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:border-emerald-400/30 dark:bg-emerald-400/10 dark:text-emerald-300',
  failed:
    'border-red-500/30 bg-red-500/10 text-red-700 dark:border-red-400/30 dark:bg-red-400/10 dark:text-red-300',
  stalled:
    'border-amber-500/30 bg-amber-500/10 text-amber-700 dark:border-amber-400/30 dark:bg-amber-400/10 dark:text-amber-300',
}

const isRunning = (status: TaskStatus) => isRunningStatus(status)
const isFailed = (status: TaskStatus) => isFailedStatus(status)

const getStatusMeta = (task: Task): { label: string; tone: TaskTone } =>
  getTaskStatusMeta(task)

const getPlatformLabel = (task: Task) => {
  const platform = task.platform || task.audioMeta?.platform || ''
  return videoPlatforms.find(item => item.value === platform)?.label || platform || '未知平台'
}

/** 秒 → 1:23 / 1:02:03，没有时长返回空串 */
const formatDuration = (seconds?: number | null) => {
  if (!seconds || !Number.isFinite(seconds) || seconds <= 0) return ''
  const total = Math.round(seconds)
  const h = Math.floor(total / 3600)
  const m = Math.floor((total % 3600) / 60)
  const s = total % 60
  const mm = h > 0 ? String(m).padStart(2, '0') : String(m)
  return h > 0 ? `${h}:${mm}:${String(s).padStart(2, '0')}` : `${mm}:${String(s).padStart(2, '0')}`
}

const pad2 = (value: number) => String(value).padStart(2, '0')

/** ISO 时间 → 刚刚 / 12 分钟前 / 今天 09:30 / 昨天 21:05 / 3 月 8 日 / 2025-03-08 */
const formatRelativeTime = (iso?: string) => {
  if (!iso) return ''
  const time = new Date(iso).getTime()
  if (Number.isNaN(time)) return ''

  const diff = Date.now() - time
  if (diff >= 0 && diff < 60_000) return '刚刚'
  if (diff >= 0 && diff < 3_600_000) return `${Math.floor(diff / 60_000)} 分钟前`
  if (diff >= 0 && diff < 86_400_000) return `${Math.floor(diff / 3_600_000)} 小时前`

  const date = new Date(time)
  const now = new Date()
  const startOfToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime()
  const clock = `${pad2(date.getHours())}:${pad2(date.getMinutes())}`
  if (time >= startOfToday) return `今天 ${clock}`
  if (time >= startOfToday - 86_400_000) return `昨天 ${clock}`
  if (date.getFullYear() === now.getFullYear())
    return `${date.getMonth() + 1} 月 ${date.getDate()} 日`
  return `${date.getFullYear()}-${pad2(date.getMonth() + 1)}-${pad2(date.getDate())}`
}

const getDateGroup = (iso?: string): DateGroupKey => {
  const time = iso ? new Date(iso).getTime() : NaN
  if (Number.isNaN(time)) return 'earlier'
  const now = new Date()
  const startOfToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime()
  if (time >= startOfToday) return 'today'
  if (time >= startOfToday - 86_400_000) return 'yesterday'
  return 'earlier'
}

const getVersionCount = (markdown: Task['markdown']) => {
  if (Array.isArray(markdown)) return markdown.length
  return markdown ? 1 : 0
}

const NoteHistory: FC<NoteHistoryProps> = ({ onSelect, selectedId }) => {
  const tasks = useTaskStore(state => state.tasks)
  const removeTask = useTaskStore(state => state.removeTask)
  const retryTask = useTaskStore(state => state.retryTask)
  const updateTaskContent = useTaskStore(state => state.updateTaskContent)

  // 搜索：输入框始终是同一受控状态，防抖只作用于结果，不会因结果为空而重新挂载
  const [query, setQuery] = useState('')
  const [debouncedQuery, setDebouncedQuery] = useState('')
  const searchInputRef = useRef<HTMLInputElement>(null)
  const [filter, setFilter] = useState<StatusFilter>('all')

  useEffect(() => {
    const timer = setTimeout(() => setDebouncedQuery(query), 300)
    return () => clearTimeout(timer)
  }, [query])

  const [menu, setMenu] = useState<{ id: string; top: number; right: number } | null>(null)
  const [deleteTarget, setDeleteTarget] = useState<Task | null>(null)
  const [renameTarget, setRenameTarget] = useState<Task | null>(null)
  const [renameDraft, setRenameDraft] = useState('')

  const fuse = useMemo(
    () =>
      new Fuse(tasks, {
        keys: ['audioMeta.title'],
        threshold: 0.4, // 匹配精度（越低越严格）
      }),
    [tasks]
  )

  const searchedTasks = useMemo(() => {
    const keyword = debouncedQuery.trim()
    return keyword ? fuse.search(keyword).map(result => result.item) : tasks
  }, [debouncedQuery, fuse, tasks])

  const visibleTasks = useMemo(
    () =>
      searchedTasks.filter(task => {
        if (filter === 'all') return true
        if (filter === 'running') return isRunning(task.status)
        if (filter === 'success') return task.status === 'SUCCESS'
        return isFailed(task.status)
      }),
    [searchedTasks, filter]
  )

  const grouped = useMemo(() => {
    const buckets: Record<DateGroupKey, Task[]> = { today: [], yesterday: [], earlier: [] }
    for (const task of visibleTasks) buckets[getDateGroup(task.createdAt)].push(task)
    return DATE_GROUPS.map(group => ({ ...group, items: buckets[group.key] })).filter(
      group => group.items.length > 0
    )
  }, [visibleTasks])

  const narrowed = filter !== 'all' || debouncedQuery.trim().length > 0
  const menuTask = menu ? (tasks.find(task => task.id === menu.id) ?? null) : null

  useEffect(() => {
    if (!menu) return
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setMenu(null)
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [menu])

  const resetFilters = () => {
    setQuery('')
    setFilter('all')
    searchInputRef.current?.focus()
  }

  const openMenu = (event: ReactMouseEvent<HTMLButtonElement>, taskId: string) => {
    event.stopPropagation()
    if (menu?.id === taskId) {
      setMenu(null)
      return
    }
    const rect = event.currentTarget.getBoundingClientRect()
    // 用 fixed 定位，避免被列表滚动容器裁掉
    const top = Math.max(8, Math.min(rect.bottom + 4, window.innerHeight - 132))
    const right = Math.max(8, window.innerWidth - rect.right)
    setMenu({ id: taskId, top, right })
  }

  const handleRetry = (taskId: string) => {
    setMenu(null)
    void retryTask(taskId)
  }

  const handleRename = (task: Task) => {
    setMenu(null)
    setRenameTarget(task)
    setRenameDraft(task.audioMeta?.title || '')
  }

  const confirmRename = () => {
    if (!renameTarget) return
    const title = renameDraft.trim()
    if (!title) return
    updateTaskContent(renameTarget.id, {
      audioMeta: { ...renameTarget.audioMeta, title },
    })
    setRenameTarget(null)
  }

  const handleDelete = (task: Task) => {
    setMenu(null)
    setDeleteTarget(task)
  }

  const confirmDelete = () => {
    if (!deleteTarget) return
    const taskId = deleteTarget.id
    setDeleteTarget(null)
    // 本地记录先移除；后端删除失败时请求层已给出提示
    void Promise.resolve(removeTask(taskId)).catch(() => undefined)
  }

  const renderCard = (task: Task) => {
    const selected = selectedId === task.id
    const running = isRunning(task.status)
    const failed = isFailed(task.status)
    const meta = getStatusMeta(task)
    // 与失败卡同一套卡住判定（转写 60s / 总结 90s / 下载 120s）
    const stall = running ? getStallState(task) : null
    const badgeLabel = stall ? `${meta.label} · 卡住` : meta.label
    const badgeTone: TaskTone = stall ? 'stalled' : meta.tone
    const title = task.audioMeta?.title || '未命名笔记'
    const duration = formatDuration(task.audioMeta?.duration)
    const relativeTime = formatRelativeTime(task.createdAt)
    const versions = getVersionCount(task.markdown)
    const progress =
      typeof task.progress === 'number' && Number.isFinite(task.progress)
        ? Math.max(0, Math.min(100, task.progress))
        : null

    return (
      <div
        key={task.id}
        role="button"
        tabIndex={0}
        aria-current={selected ? 'true' : undefined}
        aria-label={`打开笔记：${title}`}
        onClick={() => onSelect(task.id)}
        onKeyDown={event => {
          if (event.target !== event.currentTarget) return
          if (event.key === 'Enter' || event.key === ' ') {
            event.preventDefault()
            onSelect(task.id)
          }
        }}
        className={cn(
          'group border-border relative cursor-pointer rounded-md border border-l-2 px-2.5 py-2 transition-colors',
          'hover:bg-accent/60 focus-visible:ring-ring/50 focus-visible:ring-2 focus-visible:outline-none',
          selected ? 'border-l-primary bg-accent' : 'bg-card border-l-transparent'
        )}
      >
        <div className="flex min-w-0 flex-col gap-1">
          <div className="flex items-start gap-1">
            <div
              title={title}
              className="text-foreground line-clamp-2 min-w-0 flex-1 text-[13px] leading-snug font-medium break-words"
            >
              {title}
            </div>
            <button
              type="button"
              aria-label="更多操作"
              aria-haspopup="menu"
              aria-expanded={menu?.id === task.id}
              onClick={event => openMenu(event, task.id)}
              className={cn(
                'text-muted-foreground hover:bg-accent hover:text-accent-foreground shrink-0 rounded p-0.5 transition-opacity',
                'focus-visible:ring-ring/50 opacity-0 group-focus-within:opacity-100 group-hover:opacity-100 focus-visible:opacity-100 focus-visible:ring-2 focus-visible:outline-none',
                menu?.id === task.id && 'opacity-100'
              )}
            >
              <MoreHorizontal className="h-3.5 w-3.5" />
            </button>
          </div>

          <div className="text-muted-foreground line-clamp-2 text-[11px] leading-4">
            <span className="text-foreground/80 font-medium">{getPlatformLabel(task)}</span>
            {duration && (
              <>
                {' · '}
                <span className="whitespace-nowrap tabular-nums">{duration}</span>
              </>
            )}
            {relativeTime && (
              <>
                {' · '}
                <span className="whitespace-nowrap">{relativeTime}</span>
              </>
            )}
            {versions > 0 && (
              <>
                {' · '}
                <span className="whitespace-nowrap">{versions} 个版本</span>
              </>
            )}
          </div>

          <div className="flex items-center gap-1.5">
            <span
              className={cn(
                'inline-flex items-center gap-1 rounded border px-1.5 text-[10px] leading-4 font-medium',
                TONE_PILL[badgeTone]
              )}
            >
              {running && <Loader2 className="h-2.5 w-2.5 animate-spin" />}
              {badgeLabel}
            </span>
            {running && progress !== null && (
              <span className="text-muted-foreground text-[10px] tabular-nums">{progress}%</span>
            )}
            {failed && progress !== null && (
              <span className="text-muted-foreground text-[10px] tabular-nums">
                上次 {progress}%
              </span>
            )}
          </div>

          {running && (
            <div className="bg-muted h-1 w-full overflow-hidden rounded-full">
              {progress !== null ? (
                <div
                  className="h-full rounded-full bg-blue-500 transition-all duration-500"
                  style={{ width: `${progress}%` }}
                />
              ) : (
                <div className="h-full w-1/3 animate-pulse rounded-full bg-blue-500/70" />
              )}
            </div>
          )}

          {running && stall && (
            <p className="line-clamp-1 text-[10px] text-amber-600 dark:text-amber-400">
              卡在「{stall.stageLabel}」，已 {formatElapsed(stall.seconds)} 无进展
            </p>
          )}

          {failed && (
            <p
              className="line-clamp-1 text-[10px] text-red-600 dark:text-red-400"
              title={getFailureSummary(task)}
            >
              {getFailureSummary(task)}
            </p>
          )}
        </div>
      </div>
    )
  }

  return (
    <div className="flex h-full min-h-0 flex-col">
      {/* 搜索 + 筛选：常驻，不随结果分支重新挂载 */}
      <div className="border-border shrink-0 space-y-2 border-b px-2.5 py-2">
        <div className="flex items-center gap-2">
          <div className="relative w-0 min-w-0 flex-1">
            <Search className="text-muted-foreground pointer-events-none absolute top-1/2 left-2 h-3.5 w-3.5 -translate-y-1/2" />
            <input
              ref={searchInputRef}
              type="text"
              value={query}
              onChange={event => setQuery(event.target.value)}
              placeholder="搜索笔记标题…"
              aria-label="搜索笔记标题"
              className="border-input bg-background text-foreground placeholder:text-muted-foreground focus-visible:border-ring focus-visible:ring-ring/30 w-full rounded-md border py-1.5 pr-7 pl-7 text-xs outline-none focus-visible:ring-2"
            />
            {query && (
              <button
                type="button"
                aria-label="清除搜索"
                onClick={() => {
                  setQuery('')
                  searchInputRef.current?.focus()
                }}
                className="text-muted-foreground hover:bg-accent hover:text-accent-foreground absolute top-1/2 right-1 -translate-y-1/2 rounded p-0.5"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            )}
          </div>
          <span className="text-muted-foreground shrink-0 text-[10px] tabular-nums">
            {narrowed ? `${visibleTasks.length}/${tasks.length}` : `${tasks.length} 条`}
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-1" role="group" aria-label="按状态筛选">
          {FILTERS.map(item => (
            <button
              key={item.key}
              type="button"
              aria-pressed={filter === item.key}
              onClick={() => setFilter(item.key)}
              className={cn(
                'shrink-0 rounded-full border px-1.5 py-0.5 text-[10px] leading-4 whitespace-nowrap transition-colors',
                filter === item.key
                  ? 'border-primary/40 bg-primary/10 text-primary font-medium'
                  : 'border-border text-muted-foreground hover:bg-accent hover:text-accent-foreground'
              )}
            >
              {item.label}
            </button>
          ))}
        </div>
      </div>

      {/* 列表：自身单层滚动 */}
      <div
        className={cn(
          'min-h-0 flex-1 overflow-y-auto',
          (tasks.length === 0 || visibleTasks.length === 0) &&
            'flex items-center justify-center p-2'
        )}
        onScroll={() => {
          if (menu) setMenu(null)
        }}
      >
        {tasks.length === 0 || visibleTasks.length === 0 ? (
          <div className="border-border bg-muted/30 flex w-full flex-col items-center justify-center gap-2 rounded-md border border-dashed px-3 py-8 text-center">
            {tasks.length === 0 ? (
              <>
                <Inbox className="text-muted-foreground h-5 w-5" />
                <p className="text-foreground text-xs font-medium">还没有笔记</p>
                <p className="text-muted-foreground text-[11px]">
                  去生成页粘贴视频链接，生成第一条笔记
                </p>
              </>
            ) : (
              <>
                <Search className="text-muted-foreground h-5 w-5" />
                <p className="text-foreground text-xs font-medium">没有匹配结果</p>
                <p className="text-muted-foreground text-[11px]">换个关键词，或清除当前筛选</p>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  className="text-foreground h-7 text-xs"
                  onClick={resetFilters}
                >
                  清除搜索
                </Button>
              </>
            )}
          </div>
        ) : (
          <div className="flex flex-col gap-1 px-2 py-2">
            {grouped.map(group => (
              <div key={group.key} className="flex flex-col gap-1">
                <div className="bg-background/95 text-muted-foreground sticky top-0 z-10 px-1 py-1 text-[10px] font-medium backdrop-blur">
                  {group.label}
                </div>
                {group.items.map(renderCard)}
              </div>
            ))}
          </div>
        )}
      </div>

      {/* 更多操作菜单（fixed 定位，避免被滚动容器裁剪） */}
      {menu && menuTask && (
        <>
          <div className="fixed inset-0 z-40" aria-hidden="true" onClick={() => setMenu(null)} />
          <div
            role="menu"
            aria-label="任务操作"
            className="border-border bg-popover text-popover-foreground fixed z-50 w-32 rounded-md border p-1 shadow-lg"
            style={{ top: menu.top, right: menu.right }}
          >
            {isFailed(menuTask.status) && (
              <button
                type="button"
                role="menuitem"
                onClick={() => handleRetry(menuTask.id)}
                className="hover:bg-accent hover:text-accent-foreground flex w-full items-center gap-1.5 rounded px-2 py-1.5 text-left text-xs"
              >
                <RotateCcw className="h-3.5 w-3.5" />
                重试
              </button>
            )}
            <button
              type="button"
              role="menuitem"
              onClick={() => handleRename(menuTask)}
              className="hover:bg-accent hover:text-accent-foreground flex w-full items-center gap-1.5 rounded px-2 py-1.5 text-left text-xs"
            >
              <Pencil className="h-3.5 w-3.5" />
              重命名
            </button>
            <button
              type="button"
              role="menuitem"
              disabled={isRunning(menuTask.status)}
              onClick={() => handleDelete(menuTask)}
              className="hover:bg-accent hover:text-accent-foreground flex w-full items-center gap-1.5 rounded px-2 py-1.5 text-left text-xs disabled:cursor-not-allowed disabled:opacity-40 disabled:hover:bg-transparent"
            >
              <Trash2 className="h-3.5 w-3.5" />
              删除
            </button>
            {isRunning(menuTask.status) && (
              <p className="text-muted-foreground px-2 pb-1 text-[10px] leading-tight">
                任务进行中，暂不可删除
              </p>
            )}
          </div>
        </>
      )}

      {/* 删除二次确认 */}
      <Dialog open={!!deleteTarget} onOpenChange={open => !open && setDeleteTarget(null)}>
        <DialogContent className="sm:max-w-sm">
          <DialogHeader>
            <DialogTitle>删除这条笔记？</DialogTitle>
            <DialogDescription>
              「{deleteTarget?.audioMeta?.title || '未命名笔记'}
              」的生成记录会被移除，此操作无法撤销。
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button type="button" variant="outline" size="sm" onClick={() => setDeleteTarget(null)}>
              取消
            </Button>
            <Button type="button" variant="destructive" size="sm" onClick={confirmDelete}>
              删除
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* 重命名 */}
      <Dialog open={!!renameTarget} onOpenChange={open => !open && setRenameTarget(null)}>
        <DialogContent className="sm:max-w-sm">
          <DialogHeader>
            <DialogTitle>重命名笔记</DialogTitle>
            <DialogDescription>仅修改本地显示标题，不会重新生成内容。</DialogDescription>
          </DialogHeader>
          <Input
            autoFocus
            value={renameDraft}
            maxLength={120}
            onChange={event => setRenameDraft(event.target.value)}
            onKeyDown={event => {
              if (event.key === 'Enter') {
                event.preventDefault()
                confirmRename()
              }
            }}
          />
          <DialogFooter>
            <Button type="button" variant="outline" size="sm" onClick={() => setRenameTarget(null)}>
              取消
            </Button>
            <Button type="button" size="sm" disabled={!renameDraft.trim()} onClick={confirmRename}>
              保存
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}

export default NoteHistory
