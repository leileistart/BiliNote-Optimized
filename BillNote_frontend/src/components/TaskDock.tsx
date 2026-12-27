import { FC, useEffect, useMemo, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { useWorkspaceStore } from '@/store/workspaceStore'
import { useWorkspacePolling } from '@/hooks/useWorkspace'
import { formatDateTime, isActiveGroup, platformLabel, stageLabel } from '@/lib/workspace'
import { STAGE_FLOW, STAGE_LABEL, stageOfPhase } from '@/lib/taskPhases'
import { STALL_THRESHOLD_SECONDS } from '@/lib/taskFailure'
import type { WorkspaceTask } from '@/types/workspace'

/**
 * 书童 · 全局任务坞（右下角悬浮）。
 *
 * 旧版 v1.0.0 的 TaskDock 在 v2 界面改版时被整体删除，导致用户切到「笔记库 / 设置」
 * 后看不到任务跑到哪一步。这里按纸墨令牌找回：执行期显示当前动作、阶段、百分比、
 * 已等待时长、卡住提示、章节进度与最近日志；完成后给出「打开笔记 / 打开队列」入口；
 * 失败给出错误摘要与「重试」。
 */
const RECENT_FINISH_MS = 30 * 60 * 1000
const MAX_ITEMS = 4

const fmtElapsed = (sec: number) => {
  if (sec < 60) return `${sec} 秒`
  const m = Math.floor(sec / 60)
  const s = sec % 60
  return s > 0 ? `${m} 分 ${s} 秒` : `${m} 分钟`
}

const DockItem: FC<{
  task: WorkspaceTask
  now: number
  onOpenNote: (id: string) => void
  onOpenQueue: () => void
  onRetry: (id: string) => void
}> = ({ task, now, onOpenNote, onOpenQueue, onRetry }) => {
  const active = isActiveGroup(task.group)
  const failed = task.group === 'failed'
  const stage = stageOfPhase(task.status)
  const stageIdx = stage ? STAGE_FLOW.indexOf(stage) : -1
  const stageText = stageLabel(task.status, task.sub) || task.stage || '处理中'
  const pct =
    typeof task.progress === 'number' && Number.isFinite(task.progress)
      ? Math.max(0, Math.min(100, Math.round(task.progress)))
      : null
  const createdMs = new Date(task.createdAt).getTime()
  const heartbeatMs = new Date(task.updatedAt || task.createdAt).getTime()
  const elapsed = Number.isFinite(createdMs) ? Math.max(0, Math.floor((now - createdMs) / 1000)) : 0
  const silent = Number.isFinite(heartbeatMs)
    ? Math.max(0, Math.floor((now - heartbeatMs) / 1000))
    : 0
  const threshold = STALL_THRESHOLD_SECONDS[stage || 'unknown'] ?? 120
  const stalled = active && silent > threshold
  const chapters = task.chapters || []
  const currentChapter = chapters.length > 0 ? chapters[chapters.length - 1] : null
  const events = task.events || []

  return (
    <article className={`pb-dock-item${failed ? ' is-failed' : ''}`}>
      <div className="hd">
        <span className="tt" title={task.title}>{task.title}</span>
        <span className="pb-meta pb-num">{platformLabel(task.platform)}</span>
      </div>

      {active && (
        <>
          <div className="stages">
            {STAGE_FLOW.map((key, index) => (
              <span
                key={key}
                className="stage"
                data-state={index < stageIdx ? 'done' : index === stageIdx ? 'now' : 'wait'}
              >
                {STAGE_LABEL[key]}
              </span>
            ))}
          </div>
          <div className="now">
            <span className="msg">{task.message || task.stage || stageText}</span>
            <span className="pb-num">{pct !== null ? `${pct}%` : fmtElapsed(elapsed)}</span>
          </div>
          {stalled && (
            <p className="stall">
              卡在「{stageText}」，已 {fmtElapsed(silent)} 无新进展
            </p>
          )}
          {currentChapter && (
            <p className="chap">
              第 {currentChapter.index}/{currentChapter.total || chapters.length} 章
              {currentChapter.title ? ` · ${currentChapter.title}` : ''}
              {typeof currentChapter.progress === 'number' ? ` · ${currentChapter.progress}%` : ''}
            </p>
          )}
          {events.length > 0 && (
            <p className="last-log" title={events[events.length - 1].message}>
              {events[events.length - 1].ts
                ? `${formatDateTime(events[events.length - 1].ts).split(' ').pop()} `
                : ''}
              {events[events.length - 1].message}
            </p>
          )}
        </>
      )}

      {failed && (
        <p className="err">
          {task.errorTitle || '生成失败'}
          {task.errorDetail ? `：${task.errorDetail}` : ''}
        </p>
      )}

      <div className="acts">
        <button type="button" className="pb-btn pb-btn-quiet pb-btn-sm" onClick={onOpenQueue}>
          打开队列
        </button>
        {task.group === 'success' && task.documentId && (
          <button
            type="button"
            className="pb-btn pb-btn-outline pb-btn-sm"
            onClick={() => onOpenNote(task.documentId!)}
          >
            查看笔记
          </button>
        )}
        {failed && (
          <button
            type="button"
            className="pb-btn pb-btn-outline pb-btn-sm"
            onClick={() => onRetry(task.id)}
          >
            重试
          </button>
        )}
      </div>
    </article>
  )
}

const TaskDock: FC = () => {
  const navigate = useNavigate()
  const { pathname } = useLocation()
  const tasks = useWorkspaceStore(state => state.tasks)
  const retryTask = useWorkspaceStore(state => state.retryTask)
  useWorkspacePolling(3000)

  const [now, setNow] = useState(() => Date.now())
  const [expanded, setExpanded] = useState(false)
  const [dismissed, setDismissed] = useState<Record<string, true>>({})

  const items = useMemo(() => {
    return tasks
      .filter(task => !dismissed[task.id])
      .filter(task => {
        if (isActiveGroup(task.group)) return true
        if (task.group === 'canceled') return false
        const at = new Date(task.updatedAt || task.createdAt).getTime()
        return Number.isFinite(at) && now - at <= RECENT_FINISH_MS
      })
      .sort((a, b) => {
        const rank = (t: WorkspaceTask) => (t.group === 'running' ? 0 : t.group === 'queued' ? 1 : 2)
        return rank(a) - rank(b)
      })
      .slice(0, MAX_ITEMS)
  }, [tasks, dismissed, now])

  const activeCount = items.filter(task => isActiveGroup(task.group)).length
  const failedCount = items.filter(task => task.group === 'failed').length
  const finishedCount = items.length - activeCount

  useEffect(() => {
    if (activeCount === 0) return
    const timer = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [activeCount])

  // 生成页本身已有完整任务卡，坞只留角标；在其他页面有任务在跑时自动展开
  useEffect(() => {
    if (activeCount > 0 && pathname !== '/inbox') setExpanded(true)
    if (pathname === '/inbox') setExpanded(false)
  }, [activeCount, pathname])

  if (items.length === 0) return null

  const badge =
    activeCount > 0
      ? `正在整理 ${activeCount} 条`
      : failedCount > 0
        ? `需要处理 ${failedCount} 条`
        : `刚完成 ${finishedCount} 条`

  return (
    <aside className="pb-dock" aria-label="任务坞">
      {expanded ? (
        <div className="pb-dock-panel">
          <div className="pb-dock-head">
            <span>任务坞 · {badge}</span>
            <div className="acts">
              <button
                type="button"
                className="pb-btn pb-btn-quiet pb-btn-sm"
                onClick={() => navigate('/queue')}
              >
                处理队列
              </button>
              <button
                type="button"
                className="pb-btn pb-btn-quiet pb-btn-sm"
                onClick={() => setExpanded(false)}
              >
                收起
              </button>
            </div>
          </div>
          <div className="pb-dock-body">
            {items.map(task => (
              <DockItem
                key={task.id}
                task={task}
                now={now}
                onOpenNote={id => navigate(`/library/${id}`)}
                onOpenQueue={() => navigate('/queue')}
                onRetry={retryTask}
              />
            ))}
          </div>
        </div>
      ) : (
        <button type="button" className="pb-dock-pill" onClick={() => setExpanded(true)}>
          <span className="dot" />
          {badge}
          <span className="pb-caption">展开</span>
        </button>
      )}
    </aside>
  )
}

export default TaskDock
