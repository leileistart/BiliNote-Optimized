import { FC, useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useWorkspaceStore } from '@/store/workspaceStore'
import { useWorkspacePolling } from '@/hooks/useWorkspace'
import {
  confirmDeleteTask,
  formatDateTime,
  isActiveGroup,
  platformLabel,
  stageLabel,
  statusLabel,
} from '@/lib/workspace'
import { STAGE_FLOW, STAGE_LABEL, stageOfPhase } from '@/lib/taskPhases'
import {
  noteDepthLabel,
  noteStyleTypeLabel,
  resolveNoteStyleMeta,
} from '@/constant/note.ts'
import type { WorkspaceTask } from '@/types/workspace'
import BatchSection from '@/components/batch/BatchSection'

/**
 * 书童 · 处理队列。
 *
 * 版式与生成页同一套纸墨语言：
 *   三栏（排队中 / 进行中 / 最近完成）→ 任务卡 → 详情收在右侧抽屉。
 * 进度只用左缘 1px 朱线表示，不用横向进度条；失败卡用 2px 砖红左线且不出现朱线。
 *
 * 数据接线与改造前完全一致：任务来自 workspaceStore，轮询、取消、重试、跳转都没变，
 * 只换了呈现。
 */

/** 进度百分比：后端没给就不画假进度 */
const pctOf = (task: WorkspaceTask): number | null =>
  typeof task.progress === 'number' && Number.isFinite(task.progress)
    ? Math.max(0, Math.min(100, Math.round(task.progress)))
    : null

const stageTextOf = (task: WorkspaceTask) =>
  stageLabel(task.status, task.sub) || task.stage || '处理中'

/** 章节进度：后端返回 chapters 时展示当前章 */
const chapterInfo = (task: WorkspaceTask) => {
  const chapters = task.chapters || []
  if (chapters.length === 0) return null
  const total = chapters[0]?.total || chapters.length
  const current = chapters[chapters.length - 1]
  return { total, current }
}

const TaskCard: FC<{
  task: WorkspaceTask
  onDetail: () => void
  onCancel: () => void
  onRetry: () => void
  onOpenNote: () => void
  onDelete: () => void
}> = ({ task, onDetail, onCancel, onRetry, onOpenNote, onDelete }) => {
  const running = task.group === 'running'
  const failed = task.group === 'failed'
  const canceled = task.group === 'canceled'
  const active = isActiveGroup(task.group)
  const pct = pctOf(task)
  const stage = stageOfPhase(task.status)
  const stageIdx = stage ? STAGE_FLOW.indexOf(stage) : -1
  const chap = chapterInfo(task)

  return (
    <article className={failed ? 'q-card failed' : 'q-card'}>
      {/* 朱线只在进行中出现：高度 = 进度；失败卡不画朱线 */}
      {running && <span className="zhu-track" />}
      {running && pct !== null && <span className="zhu" style={{ height: `${pct}%` }} />}

      <div className="q-top">
        <span className="pf">{platformLabel(task.platform)}</span>
        <span className="tm">{formatDateTime(task.createdAt)}</span>
      </div>

      <h3 className="q-tt">{task.title}</h3>

      {active && (
        <div className="q-now">
          <span className="st">{task.message || task.stage || stageTextOf(task)}</span>
          <span className="pc">{pct !== null ? `${pct}%` : '—'}</span>
        </div>
      )}

      {running && (
        <div className="q-steps">
          {STAGE_FLOW.map((key, index) => (
            <span
              key={key}
              className="q-step"
              data-state={index < stageIdx ? 'done' : index === stageIdx ? 'now' : 'wait'}
            >
              <span className="dot" />
              {STAGE_LABEL[key]}
            </span>
          ))}
        </div>
      )}

      {chap && (
        <div className="q-chap">
          <div className="row">
            <span className="lb">章节进度</span>
            <span className="vl">
              第 {chap.current?.index || 1}/{chap.total} 章
              {typeof chap.current?.progress === 'number' ? ` · ${chap.current.progress}%` : ''}
            </span>
          </div>
          {chap.current?.title && <p className="ct">{chap.current.title}</p>}
        </div>
      )}

      {failed && (
        <p className="q-err">
          {task.errorTitle || '生成失败'}
          {task.errorDetail ? `：${task.errorDetail}` : ''}
        </p>
      )}
      {canceled && <p className="q-err">已取消，可重试</p>}

      <div className="q-acts">
        <button type="button" className="pb-btn pb-btn-quiet pb-btn-sm" onClick={onDetail}>
          详情
        </button>
        {active && (
          <button type="button" className="pb-btn pb-btn-quiet pb-btn-sm" onClick={onCancel}>
            取消
          </button>
        )}
        {(failed || canceled) && (
          <button type="button" className="pb-btn pb-btn-outline pb-btn-sm" onClick={onRetry}>
            重试
          </button>
        )}
        {task.group === 'success' && task.documentId && (
          <button type="button" className="pb-btn pb-btn-outline pb-btn-sm" onClick={onOpenNote}>
            打开笔记
          </button>
        )}
        {task.group !== 'running' && (
          <button type="button" className="pb-btn pb-btn-quiet pb-btn-sm" onClick={onDelete}>
            删除
          </button>
        )}
      </div>
    </article>
  )
}

const QueueColumn: FC<{
  title: string
  count: number
  tasks: WorkspaceTask[]
  emptyText: string
  onDetail: (id: string) => void
  onCancel: (id: string) => void
  onRetry: (id: string) => void
  onOpenNote: (documentId: string) => void
  onDelete: (id: string) => void
}> = ({ title, count, tasks, emptyText, onDetail, onCancel, onRetry, onOpenNote, onDelete }) => (
  <section className="q-col">
    <div className="q-col-head">
      <h2>{title}</h2>
      <span className="n">{count}</span>
    </div>
    {tasks.length === 0 ? (
      <p className="q-empty">{emptyText}</p>
    ) : (
      tasks.map(task => (
        <TaskCard
          key={task.id}
          task={task}
          onDetail={() => onDetail(task.id)}
          onCancel={() => onCancel(task.id)}
          onRetry={() => onRetry(task.id)}
          onOpenNote={() => task.documentId && onOpenNote(task.documentId)}
          onDelete={() => onDelete(task.id)}
        />
      ))
    )}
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
  const removeTask = useWorkspaceStore(state => state.removeTask)
  const [detailId, setDetailId] = useState<string | null>(null)

  useWorkspacePolling(3000)

  useEffect(() => {
    refreshTasks({ page: 1, pageSize: 50, keyword: undefined, platform: undefined, status: undefined })
  }, [refreshTasks])

  const detailTask = tasks.find(task => task.id === detailId) || null
  const detailStyleMeta = detailTask ? resolveNoteStyleMeta(detailTask.formData || {}) : null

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

  const openNote = (documentId: string) => navigate(`/library/${documentId}`)

  const handleDelete = async (taskId: string) => {
    const task = tasks.find(item => item.id === taskId)
    if (!confirmDeleteTask(task?.title || '这条任务')) return
    await removeTask(taskId)
    if (detailId === taskId) setDetailId(null)
  }

  return (
    <div className="pb-queue">
      <header className="q-head">
        <div>
          <h1 className="pb-title-l">处理队列</h1>
          <p className="pb-meta">
            排队 {queued.length} · 进行中 {running.length} · 最近完成 {finished.length}
            {running.length > 0 ? ' · 每 3 秒自动刷新' : ''}
          </p>
        </div>
        <div className="acts">
          <button
            type="button"
            className="pb-btn pb-btn-outline pb-btn-sm"
            onClick={() => {
              refreshTasks({ page: 1 })
              refreshActiveTasks()
            }}
            disabled={tasksLoading}
          >
            {tasksLoading ? '刷新中…' : '刷新'}
          </button>
        </div>
      </header>

      {taskError && tasks.length === 0 && (
        <div className="notice danger">
          <div>
            <b>暂时读不到任务</b>
            <p className="pb-caption" style={{ marginTop: 4 }}>{taskError}</p>
          </div>
        </div>
      )}

      <div className="q-cols">
        <QueueColumn
          title="排队中"
          count={queued.length}
          tasks={queued}
          emptyText="队列为空"
          onDetail={setDetailId}
          onCancel={cancelTask}
          onRetry={retryTask}
          onOpenNote={openNote}
          onDelete={handleDelete}
        />
        <QueueColumn
          title="进行中"
          count={running.length}
          tasks={running}
          emptyText="没有正在处理的任务"
          onDetail={setDetailId}
          onCancel={cancelTask}
          onRetry={retryTask}
          onOpenNote={openNote}
          onDelete={handleDelete}
        />
        <QueueColumn
          title="最近完成"
          count={finished.length}
          tasks={finished}
          emptyText="还没有完成记录"
          onDetail={setDetailId}
          onCancel={cancelTask}
          onRetry={retryTask}
          onOpenNote={openNote}
          onDelete={handleDelete}
        />
      </div>

      {/* FR-34 · 批次分区 */}
      <BatchSection />

      {/* 详情抽屉：与生成页读法抽屉同一套结构 */}
      {detailId && (
        <div className="sheet">
          <div className="scrim" onClick={() => setDetailId(null)} />
          <div className="panel">
            <div className="panel-head">
              <div>
                <h2 className="pb-title-m">{detailTask?.title || '任务详情'}</h2>
                <p className="id">{detailTask ? detailTask.id : '任务可能已被删除'}</p>
              </div>
              <button
                type="button"
                className="pb-btn pb-btn-quiet pb-btn-sm"
                onClick={() => setDetailId(null)}
              >
                关闭
              </button>
            </div>

            {detailTask && (
              <>
                <div className="kv">
                  <div>
                    <div className="k">平台</div>
                    <div className="v">{platformLabel(detailTask.platform)}</div>
                  </div>
                  <div>
                    <div className="k">阶段</div>
                    <div className="v">{detailTask.stage || stageTextOf(detailTask)}</div>
                  </div>
                  <div>
                    <div className="k">进度</div>
                    <div className="v pb-num">
                      {pctOf(detailTask) !== null ? `${pctOf(detailTask)}%` : '—'}
                    </div>
                  </div>
                  <div>
                    <div className="k">状态</div>
                    {/* 按任务组显示（排队中 / 进行中 / 已完成 / 失败 / 已取消），与「阶段」区分开 */}
                    <div className="v">{statusLabel(detailTask.group)}</div>
                  </div>
                  <div>
                    <div className="k">笔记类型</div>
                    <div className="v">
                      {detailStyleMeta?.explicit
                        ? noteStyleTypeLabel(detailStyleMeta.noteStyleType)
                        : '—'}
                    </div>
                  </div>
                  <div>
                    <div className="k">笔记深度</div>
                    <div className="v">
                      {detailStyleMeta?.explicit ? noteDepthLabel(detailStyleMeta.noteDepth) : '—'}
                    </div>
                  </div>
                  <div>
                    <div className="k">创建时间</div>
                    <div className="v pb-num">{formatDateTime(detailTask.createdAt)}</div>
                  </div>
                  <div>
                    <div className="k">更新时间</div>
                    <div className="v pb-num">
                      {formatDateTime(detailTask.updatedAt || detailTask.createdAt)}
                    </div>
                  </div>
                </div>

                {detailTask.chapters && detailTask.chapters.length > 0 && (
                  <>
                    <div className="sub-head">章节进度</div>
                    <div className="chap-list">
                      {detailTask.chapters.map((chapter, index) => (
                        <div key={`${chapter.index}-${index}`} className="row">
                          <span className="ix">第 {chapter.index} 章</span>
                          <span className="tt">{chapter.title || ''}</span>
                          <span className="pc">
                            {typeof chapter.progress === 'number'
                              ? `${chapter.progress}%`
                              : chapter.status || ''}
                          </span>
                        </div>
                      ))}
                    </div>
                  </>
                )}

                {detailTask.group === 'failed' && (
                  <>
                    <div className="sub-head">失败原因</div>
                    <div className="fail-box">
                      <div className="t">{detailTask.errorTitle || '生成失败'}</div>
                      {detailTask.errorDetail && <div className="d">{detailTask.errorDetail}</div>}
                      {detailTask.errorSuggestion && (
                        <div className="s">下一步：{detailTask.errorSuggestion}</div>
                      )}
                    </div>
                  </>
                )}

                {detailTask.events && detailTask.events.length > 0 && (
                  <>
                    <div className="sub-head">执行日志（{detailTask.events.length}）</div>
                    <div className="log">
                      {detailTask.events.map((event, index) => (
                        <div key={`${event.ts}-${index}`} className="ln">
                          <span className="ts">
                            {event.ts ? formatDateTime(event.ts).split(' ').pop() : '--:--'}
                          </span>
                          <span className="ms">{event.message}</span>
                        </div>
                      ))}
                    </div>
                  </>
                )}

                <div className="panel-foot">
                  {isActiveGroup(detailTask.group) && (
                    <button
                      type="button"
                      className="pb-btn pb-btn-outline"
                      onClick={() => cancelTask(detailTask.id)}
                    >
                      取消任务
                    </button>
                  )}
                  {(detailTask.group === 'failed' || detailTask.group === 'canceled') && (
                    <button
                      type="button"
                      className="pb-btn pb-btn-solid"
                      onClick={() => retryTask(detailTask.id)}
                    >
                      重试
                    </button>
                  )}
                  {detailTask.group === 'success' && detailTask.documentId && (
                    <button
                      type="button"
                      className="pb-btn pb-btn-solid"
                      onClick={() => openNote(detailTask.documentId!)}
                    >
                      打开笔记
                    </button>
                  )}
                  {detailTask.group === 'success' && !detailTask.documentId && (
                    <span className="pb-caption">任务已完成，可在「笔记库」查看生成的笔记</span>
                  )}
                  {!isActiveGroup(detailTask.group) && (
                    <button
                      type="button"
                      className="pb-btn pb-btn-quiet"
                      onClick={() => handleDelete(detailTask.id)}
                    >
                      删除任务
                    </button>
                  )}
                </div>
              </>
            )}
          </div>
        </div>
      )}
    </div>
  )
}

export default QueuePage
