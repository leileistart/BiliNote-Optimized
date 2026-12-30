import { FC, CSSProperties, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import toast from 'react-hot-toast'
import { uploadFile } from '@/services/upload'
import { useModelStore } from '@/store/modelStore'
import { useWorkspaceStore } from '@/store/workspaceStore'
import { useWorkspacePolling } from '@/hooks/useWorkspace'
import {
  confirmDeleteTask,
  detectPlatform,
  extractUrlFromText,
  formatDateTime,
  isActiveGroup,
  stageLabel,
} from '@/lib/workspace'
import { GEN_STEPS, genStepIndex, stageOfPhase, subText } from '@/lib/taskPhases'
import { STALL_THRESHOLD_SECONDS } from '@/lib/taskFailure'
import { videoPlatforms } from '@/constant/note'
import { STORAGE_KEYS } from '@/lib/brand'
import { type NoteDepth, type NoteStyleType } from '@/constant/note'
import type { WorkspaceTask } from '@/types/workspace'
import TranscribeOptions, {
  DEFAULT_TRANSCRIBE_OPTIONS,
  type TranscribeOptionsValue,
} from '@/components/TranscribeOptions'
import NoteCover, { cardStatText, formatCardDuration } from '@/components/NoteCover'

/**
 * 书童 · 生成页（工作台首页），按 1.0.6 已确认界面稿落地。
 *
 * 版式顺序：一句提问 → 输入纸（平台 + 链接 + 唯一实心按钮）→ 读法一行（只读回显 + 单一「改读法」入口）
 * → 贴边状态条（默认一行，点开才是任务卡与失败行；一线朱按进度，有失败切砖红、朱线互斥消失）
 * → 最近整理完的（16:10 封面图 / 文字书封 + 「时长 → 字数」）。
 *
 * 提交、本地上传、转写策略、重试的数据接线保持不变；所有能力收进抽屉，不删功能。
 */

/** 已等待秒数 → 人话 */
const fmtElapsed = (sec: number) => {
  if (sec < 60) return `${sec} 秒`
  const m = Math.floor(sec / 60)
  const s = sec % 60
  return s > 0 ? `${m} 分 ${s} 秒` : `${m} 分钟`
}

const humanStageText = (task: WorkspaceTask) =>
  subText(task.sub) || subText(task.stage) || stageLabel(task.status, task.sub) || '处理中'

const latestEventText = (task: WorkspaceTask) => {
  const events = task.events || []
  for (let i = events.length - 1; i >= 0; i -= 1) {
    if (events[i]?.message) return events[i].message
  }
  return task.message || humanStageText(task)
}

const TaskEventLog: FC<{ events: WorkspaceTask['events'] }> = ({ events }) => {
  const list = events || []
  return (
    <div className="bd">
      {list.length === 0 ? (
        <div>暂无日志，等待后端推送…</div>
      ) : (
        list.map((ev, index) => (
          <div key={`${ev.ts}-${index}`}>
            <span className="pb-num">{ev.ts ? formatDateTime(ev.ts).split(' ').pop() : '--:--:--'}</span>
            {'  '}
            {ev.message}
          </div>
        ))
      )}
    </div>
  )
}

const TaskCard: FC<{ task: WorkspaceTask; onOpenQueue: () => void }> = ({ task, onOpenQueue }) => {
  const stepIdx = genStepIndex(task)
  const step = GEN_STEPS[stepIdx]
  const [showLog, setShowLog] = useState(false)
  const [now, setNow] = useState(() => Date.now())

  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [])

  const pct =
    typeof task.progress === 'number' && Number.isFinite(task.progress)
      ? Math.max(0, Math.min(100, Math.round(task.progress)))
      : null
  const stageKey = stageOfPhase(task.status) || 'unknown'
  const threshold = STALL_THRESHOLD_SECONDS[stageKey] ?? 120
  const createdMs = new Date(task.createdAt).getTime()
  const heartbeatMs = new Date(task.updatedAt || task.createdAt).getTime()
  const elapsed = Number.isFinite(createdMs) ? Math.max(0, Math.floor((now - createdMs) / 1000)) : 0
  const silent = Number.isFinite(heartbeatMs) ? Math.max(0, Math.floor((now - heartbeatMs) / 1000)) : 0
  const stalled = silent > threshold
  const chapters = task.chapters || []
  const currentChapter = chapters.length > 0 ? chapters[chapters.length - 1] : null

  return (
    <div className="task-card">
      <div className="task-top">
        <span className="task-title">{task.title}</span>
        <span className="task-stage pb-num">
          第 {stepIdx + 1} / {GEN_STEPS.length} 步 · {step.label}
          {pct !== null ? ` · ${pct}%` : ''}
        </span>
      </div>
      <div className="task-now-line">
        <span className="msg">{latestEventText(task)}</span>
        <span className="wait">已等待 {fmtElapsed(elapsed)}</span>
      </div>
      <div className="task-steps">
        {GEN_STEPS.map((item, index) => (
          <span
            key={item.label}
            className="task-step"
            data-state={index < stepIdx ? 'done' : index === stepIdx ? 'now' : 'wait'}
          >
            <span className="dot" />
            {item.label}
          </span>
        ))}
      </div>
      <p className="step-detail">{step.detail}</p>
      {currentChapter && (
        <div className="task-chap">
          <span className="lb">章节进度</span>
          <span className="vl pb-num">
            第 {currentChapter.index}/{currentChapter.total || chapters.length} 章
            {typeof currentChapter.progress === 'number' ? ` · ${currentChapter.progress}%` : ''}
          </span>
          {currentChapter.title && <p className="ct">{currentChapter.title}</p>}
        </div>
      )}
      {stalled && (
        <p className="task-stall">
          卡在「{humanStageText(task)}」，已 {fmtElapsed(silent)} 无新进展（阈值 {threshold} 秒）；可继续等待或到处理队列重试。
        </p>
      )}
      <div className="log">
        <button
          type="button"
          className="hd"
          aria-expanded={showLog}
          onClick={() => setShowLog(v => !v)}
        >
          <span>执行日志{(task.events || []).length > 0 ? `（${task.events!.length}）` : ''}</span>
          <span className="pb-caption">{showLog ? '收起 ▴' : '展开 ▾'}</span>
        </button>
        {showLog && <TaskEventLog events={task.events} />}
      </div>
      <div className="task-foot">
        <span className="pb-caption">完整阶段与日志也可在处理队列查看</span>
        <button type="button" className="pb-btn pb-btn-quiet pb-btn-sm" onClick={onOpenQueue}>
          打开队列
        </button>
      </div>
    </div>
  )
}

const FailRow: FC<{
  task: WorkspaceTask
  onRetry: () => void
  onOpenQueue: () => void
  onDelete: () => void
}> = ({ task, onRetry, onOpenQueue, onDelete }) => {
  const [open, setOpen] = useState(false)
  const [showLog, setShowLog] = useState(false)
  const stageText = humanStageText(task)
  const reason = task.errorTitle || task.errorDetail || stageText
  const kept = task.documentId ? '已经生成的笔记仍在笔记库里' : '任务记录与执行日志'

  return (
    <div className="fail-row">
      <div className="fail-row-main">
        <span className="fail-mark">!</span>
        <div className="fail-sum">
          <span className="ft">{task.title}</span>
          <span className="fr">{reason}</span>
        </div>
        <div className="fail-ops">
          <button type="button" className="pb-btn pb-btn-outline pb-btn-sm" onClick={onRetry}>
            重试
          </button>
          <button
            type="button"
            className="pb-btn pb-btn-quiet pb-btn-sm"
            aria-expanded={open}
            onClick={() => setOpen(v => !v)}
          >
            {open ? '收起 ▴' : '详情 ▾'}
          </button>
          <button type="button" className="pb-btn pb-btn-quiet pb-btn-sm" onClick={onDelete}>
            删除
          </button>
        </div>
      </div>
      {open && (
        <div className="fail-more">
          <div className="fail-grid">
            <div className="fail-sec">
              <div className="lb">卡在哪一步</div>
              <p>{stageText}</p>
            </div>
            <div className="fail-sec">
              <div className="lb">发生了什么</div>
              <p>{task.errorDetail || task.errorTitle || '没有更多信息'}</p>
            </div>
            <div className="fail-sec">
              <div className="lb">已经保留了什么</div>
              <p>{kept}</p>
            </div>
            <div className="fail-sec">
              <div className="lb">下一步</div>
              <p>{task.errorSuggestion || '可直接点「重试」重新提交，或打开处理队列查看完整记录。'}</p>
            </div>
          </div>
          <div className="fail-foot">
            <button
              type="button"
              className="pb-btn pb-btn-quiet pb-btn-sm"
              aria-expanded={showLog}
              onClick={() => setShowLog(v => !v)}
            >
              {showLog ? '收起执行日志' : '查看执行日志'}
            </button>
            <button type="button" className="pb-btn pb-btn-quiet pb-btn-sm" onClick={onOpenQueue}>
              打开处理队列
            </button>
          </div>
          {showLog && (
            <div className="log">
              <TaskEventLog events={task.events} />
            </div>
          )}
        </div>
      )}
    </div>
  )
}

const InboxPage: FC = () => {
  const navigate = useNavigate()
  const [url, setUrl] = useState('')
  const [platform, setPlatform] = useState('bilibili')
  const [submitting, setSubmitting] = useState(false)
  const [uploading, setUploading] = useState(false)
  const [statusOpen, setStatusOpen] = useState(false)
  const [dufaOpen, setDufaOpen] = useState(false)
  // 读法：详略与模型可在抽屉改；内容形态 / 格式 / 下载质量沿用 handoff 定稿常量，不铺开成选项墙
  const noteStyleType: NoteStyleType = 'general'
  const [noteDepth, setNoteDepth] = useState<NoteDepth>('standard')
  const formats: string[] = ['toc', 'summary']
  const [modelName, setModelName] = useState('')
  const quality = 'medium' as const
  const videoUnderstand = false
  const extras = ''
  // 与设置页共用 DEFAULT_TRANSCRIBE_OPTIONS：默认跟随全局，不会静默改写用户设置
  const [transcribe, setTranscribe] = useState<TranscribeOptionsValue>(DEFAULT_TRANSCRIBE_OPTIONS)
  const fileInputRef = useRef<HTMLInputElement>(null)

  const tasks = useWorkspaceStore(state => state.tasks)
  const documents = useWorkspaceStore(state => state.documents)
  const documentsTotal = useWorkspaceStore(state => state.documentsTotal)
  const taskError = useWorkspaceStore(state => state.taskError)
  const refreshTasks = useWorkspaceStore(state => state.refreshTasks)
  const submitToInbox = useWorkspaceStore(state => state.submitToInbox)
  const retryTask = useWorkspaceStore(state => state.retryTask)
  const removeTask = useWorkspaceStore(state => state.removeTask)

  const modelList = useModelStore(state => state.modelList)
  const loadEnabledModels = useModelStore(state => state.loadEnabledModels)

  useWorkspacePolling(3000)

  useEffect(() => {
    loadEnabledModels()
    refreshTasks({ page: 1, pageSize: 50, keyword: undefined, platform: undefined, status: undefined })
  }, [loadEnabledModels, refreshTasks])

  // 抽屉键盘可达：Esc 关闭读法弹层
  useEffect(() => {
    if (!dufaOpen) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setDufaOpen(false)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [dufaOpen])

  const defaultModel = useMemo(() => {
    if (modelList.length === 0) return null
    try {
      const raw = localStorage.getItem(STORAGE_KEYS.defaultModel)
      if (raw) {
        const saved = JSON.parse(raw) as { model_name?: string; provider_id?: string }
        const matched = modelList.find(
          m => m.model_name === saved.model_name && m.provider_id === saved.provider_id,
        )
        if (matched) return matched
      }
    } catch {
      /* ignore */
    }
    return modelList[0]
  }, [modelList])

  // 列表与计数同源：不截断条数，避免「状态条写 1 条、抽屉里 2 条」
  const activeTasks = useMemo(() => tasks.filter(task => isActiveGroup(task.group)), [tasks])
  const failedTasks = useMemo(() => tasks.filter(task => task.group === 'failed'), [tasks])

  const recentDocuments = useMemo(
    () =>
      [...documents]
        .sort((a, b) => new Date(b.createdAt).getTime() - new Date(a.createdAt).getTime())
        .slice(0, 4),
    [documents],
  )

  const handleUrlChange = (value: string) => {
    setUrl(value)
    const detected = detectPlatform(extractUrlFromText(value))
    if (detected) setPlatform(detected)
  }

  const handleUpload = async (file: File) => {
    setUploading(true)
    try {
      const formData = new FormData()
      formData.append('file', file)
      const data: any = await uploadFile(formData)
      const uploadedUrl = data?.url
      if (!uploadedUrl) throw new Error('上传结果缺少文件地址')
      setUrl(uploadedUrl)
      setPlatform('local')
      toast.success('视频已上传，确认后开始读')
    } catch (error: any) {
      toast.error(error?.msg || error?.message || '上传失败，请重试')
    } finally {
      setUploading(false)
    }
  }

  const handleSubmit = async () => {
    const value = extractUrlFromText(url)
    if (!value) {
      toast.error(platform === 'local' ? '请先选择本地音视频文件' : '请先粘贴视频链接')
      return
    }
    // 把清理后的纯链接回填到输入框，避免中文分享口令残留影响用户复核
    if (value !== url) setUrl(value)
    if (!defaultModel) {
      toast.error('还没有可用模型，请先到「设置 → 模型供应商」添加')
      return
    }
    setSubmitting(true)
    try {
      const chosen = modelName ? modelList.find(m => m.model_name === modelName) : undefined
      await submitToInbox({
        videoUrl: value,
        platform,
        transcribe,
        note: {
          modelName: chosen?.model_name,
          providerId: chosen?.provider_id,
          noteStyleType,
          noteDepth,
          format: formats,
          quality,
          videoUnderstanding: videoUnderstand,
          extras,
        },
      })
      setUrl('')
      setStatusOpen(true)
      await refreshTasks({ page: 1 })
    } catch (error: any) {
      if (error?.data?.reason === 'transcriber_model_not_ready') {
        const downloading = error?.data?.downloading
        toast.error(
          downloading ? '转写模型正在下载中，请稍候再提交' : '转写模型尚未下载，请先到「音频转写配置」下载',
        )
        if (!downloading) navigate('/settings/transcriber')
      } else {
        toast.error(error?.msg || error?.message || '提交失败，请重试')
      }
    } finally {
      setSubmitting(false)
    }
  }

  const transcribeSummary = [
    transcribe.transcriber_type || '跟随全局引擎',
    transcribe.whisper_model_size || null,
    transcribe.whisper_device === 'cuda'
      ? 'GPU'
      : transcribe.whisper_device === 'cpu'
        ? 'CPU'
        : null,
    transcribe.language !== 'auto' ? transcribe.language : null,
  ]
    .filter(Boolean)
    .join(' · ')

  const dufaChanged =
    noteDepth !== 'standard' ||
    Boolean(modelName) ||
    transcribe.transcriber_type !== DEFAULT_TRANSCRIBE_OPTIONS.transcriber_type ||
    transcribe.whisper_model_size !== DEFAULT_TRANSCRIBE_OPTIONS.whisper_model_size ||
    transcribe.whisper_device !== DEFAULT_TRANSCRIBE_OPTIONS.whisper_device ||
    transcribe.language !== DEFAULT_TRANSCRIBE_OPTIONS.language

  const firstActive = activeTasks[0]
  const firstPct =
    firstActive && typeof firstActive.progress === 'number' && Number.isFinite(firstActive.progress)
      ? Math.max(0, Math.min(100, Math.round(firstActive.progress)))
      : null
  const hasFail = failedTasks.length > 0
  const hasActive = activeTasks.length > 0
  const latest = recentDocuments[0]
  const latestStat = latest ? cardStatText(latest) : ''
  const showFactLine = Boolean(latest && formatCardDuration(latest.duration) && latestStat.includes('→'))

  return (
    <div className="h-full overflow-y-auto px-4 pb-24 sm:px-6">
      <div className="pb-gen">
        {/* 首屏第一行是事实句；有真实时长与字数才给，没有就不硬凑 */}
        {showFactLine && <p className="pb-eyebrow">{latestStat}</p>}
        <h1 className="gen-lede">链接放这儿，笔记随后就到。</h1>
        <p className="gen-sub">
          书童把音视频读成两份文本：笔记，和去口水的书面原文。转写只在需要核对时才露脸。
        </p>

        {/* 一级主链路置顶：输入纸是全页唯一的实心按钮 */}
        <div className="paper-input">
          <select
            value={platform}
            onChange={e => setPlatform(e.target.value)}
            aria-label="平台"
          >
            {videoPlatforms.map(p => (
              <option key={p.value} value={p.value}>
                {p.label}
              </option>
            ))}
          </select>
          <span className="vline" />
          <input
            value={url}
            onChange={e => handleUrlChange(e.target.value)}
            onKeyDown={e => {
              if (e.key === 'Enter') handleSubmit()
            }}
            placeholder="粘贴视频、图文、播客链接，或整段分享文案"
            aria-label="链接"
          />
          <button
            type="button"
            className="pb-btn pb-btn-solid"
            onClick={handleSubmit}
            disabled={submitting || uploading}
          >
            {submitting ? '正在读…' : '开始读'}
          </button>
        </div>

        {platform === 'local' && (
          <div
            className="upload"
            onDragOver={e => {
              e.preventDefault()
              e.stopPropagation()
            }}
            onDrop={e => {
              e.preventDefault()
              const file = e.dataTransfer.files?.[0]
              if (file) handleUpload(file)
            }}
          >
            <span>
              {uploading
                ? '上传中，请稍候…'
                : url
                  ? `已选择本地文件：${url}`
                  : '本地音视频：拖拽到这里，或点右侧选择文件，上传后自动填入链接栏'}
            </span>
            <button
              type="button"
              className="pb-btn pb-btn-outline pb-btn-sm"
              onClick={() => fileInputRef.current?.click()}
              disabled={uploading}
            >
              选择文件
            </button>
            <input
              ref={fileInputRef}
              type="file"
              accept="video/*,audio/*"
              className="hidden"
              onChange={e => {
                const file = e.target.files?.[0]
                if (file) handleUpload(file)
                e.target.value = ''
              }}
            />
          </div>
        )}

        <p className="support">
          支持 B 站 / YouTube / 抖音 / 快手 / 小红书 / 小宇宙播客 / 本地音视频
        </p>

        {!defaultModel && (
          <div className="notice warn">
            <span>还没有可用模型。先在「设置 → 模型供应商」里加一个。</span>
            <button
              type="button"
              className="pb-btn pb-btn-outline pb-btn-sm"
              onClick={() => navigate('/settings/model')}
            >
              去添加
            </button>
          </div>
        )}
        {taskError && !tasks.length && (
          <div className="notice info">
            <span>{taskError}</span>
          </div>
        )}

        {/* 读法一行：只读回显 + 单一入口；产物是常量，只在抽屉里说明 */}
        <div className="dufa-row">
          <span className="dufa-summary">
            <span>
              详略 <b>{noteDepth === 'brief' ? '简略' : '完整'}</b>
            </span>
            <span className="sep">·</span>
            <span>
              模型 <b>{modelName || defaultModel?.model_name || '跟随默认'}</b>
            </span>
            {dufaChanged && <span className="dufa-changed">已改</span>}
          </span>
          <button
            type="button"
            className="pb-btn pb-btn-quiet"
            onClick={() => setDufaOpen(true)}
          >
            改读法 ▾
          </button>
        </div>

        {/* 二级 · 贴边状态条：默认一行；无失败时左缘 1px 朱线按进度，有失败切砖红、无朱线 */}
        {(hasActive || hasFail) && (
          <div
            className={`status-strip${hasFail ? ' has-fail' : ''}${!hasFail && firstPct !== null ? ' has-thread' : ''}`}
            style={firstPct !== null ? ({ '--thread': `${firstPct}%` } as CSSProperties) : undefined}
          >
            <div className="status-line">
              {hasActive && firstActive ? (
                <span className="status-run">
                  正在整理 {activeTasks.length} 条：
                  <span className="status-msg">
                    {humanStageText(firstActive)} · {latestEventText(firstActive)}
                  </span>
                </span>
              ) : (
                <span className="status-run">当前没有正在整理的任务</span>
              )}
              {hasFail && (
                <span className="status-fail">
                  <i className="ex">!</i>
                  {failedTasks.length} 条没成功
                </span>
              )}
              <button
                type="button"
                className="status-toggle"
                aria-expanded={statusOpen}
                aria-controls="statusDrawer"
                onClick={() => setStatusOpen(v => !v)}
              >
                {statusOpen ? '收起状态详情 ▴' : '查看状态详情 ▾'}
              </button>
            </div>
            {statusOpen && (
              <div className="status-drawer" id="statusDrawer">
                {hasActive && (
                  <>
                    <p className="drawer-label">正在整理</p>
                    {activeTasks.map(task => (
                      <TaskCard
                        key={task.id}
                        task={task}
                        onOpenQueue={() => navigate('/queue')}
                      />
                    ))}
                  </>
                )}
                {hasFail && (
                  <>
                    <p className="drawer-label" style={hasActive ? { marginTop: 24 } : undefined}>
                      没成功的
                    </p>
                    <div className="fail-slot">
                      {failedTasks.map(task => (
                        <FailRow
                          key={task.id}
                          task={task}
                          onRetry={() => retryTask(task.id)}
                          onOpenQueue={() => navigate('/queue')}
                          onDelete={() => {
                            if (confirmDeleteTask(task.title)) removeTask(task.id)
                          }}
                        />
                      ))}
                    </div>
                  </>
                )}
              </div>
            )}
          </div>
        )}

        {/* 一级 · 最近整理完的：封面图 / 文字书封 + 时长 → 字数 */}
        <div className="section-head">
          <h2>最近整理完的</h2>
          <span className="pb-micro">按整理完的时间排</span>
        </div>
        {recentDocuments.length === 0 ? (
          <div className="idle-card">
            <p className="pb-prose">还没有笔记。0 篇。</p>
            <p className="pb-caption">贴一条链接，整理完成后会出现在这里。</p>
          </div>
        ) : (
          <>
            <div className="recent-grid">
              {recentDocuments.map(doc => (
                <button
                  key={doc.id}
                  type="button"
                  className="recent-card"
                  onClick={() => navigate(`/library/${doc.id}`)}
                >
                  <NoteCover
                    id={doc.id}
                    title={doc.title}
                    platform={doc.platform}
                    duration={doc.duration}
                    coverUrl={doc.coverUrl}
                  />
                  <div className="recent-body">
                    <div className="tt">{doc.title}</div>
                    <div className="st">{cardStatText(doc)}</div>
                  </div>
                </button>
              ))}
            </div>
            <div className="recent-foot">
              <button
                type="button"
                className="pb-btn pb-btn-quiet pb-meta"
                onClick={() => navigate('/library')}
              >
                全部 {documentsTotal || documents.length} 篇 →
              </button>
            </div>
          </>
        )}

        {/* 读法抽屉：模型 / 详略 / 转写策略完整保留，产物是常量只在说明里出现 */}
        {dufaOpen && (
          <div className="sheet" role="dialog" aria-modal="true" aria-label="读法">
            <div className="scrim" onClick={() => setDufaOpen(false)} />
            <div className="panel">
              <div className="panel-head">
                <div>
                  <h2 className="pb-title-m">读法</h2>
                  <p className="pb-caption">
                    只影响这一篇；留空的项跟随「设置」里的全局值。当前转写：{transcribeSummary || '跟随全局引擎'}。
                  </p>
                </div>
                <button
                  type="button"
                  className="pb-btn pb-btn-quiet pb-btn-sm"
                  onClick={() => setDufaOpen(false)}
                >
                  关闭
                </button>
              </div>

              <div className="sub-head">模型</div>
              <div className="field">
                <select
                  value={modelName}
                  onChange={e => setModelName(e.target.value)}
                  aria-label="模型"
                >
                  <option value="">
                    跟随默认模型{defaultModel ? `（${defaultModel.model_name}）` : ''}
                  </option>
                  {modelList.map(m => (
                    <option key={`${m.provider_id}-${m.model_name}`} value={m.model_name}>
                      {m.model_name}
                    </option>
                  ))}
                </select>
              </div>

              <div className="sub-head">笔记详略</div>
              <div className="choice-grid two">
                {[
                  { value: 'brief' as NoteDepth, label: '简略', desc: '只留核心结论与关键步骤' },
                  { value: 'standard' as NoteDepth, label: '完整', desc: '保留论证、例子与操作步骤' },
                ].map(item => (
                  <button
                    key={item.value}
                    type="button"
                    className="choice"
                    aria-pressed={noteDepth === item.value}
                    onClick={() => setNoteDepth(item.value)}
                  >
                    <div className="k">{item.label}</div>
                    <div className="d">{item.desc}</div>
                  </button>
                ))}
              </div>
              <p className="pb-caption" style={{ marginTop: 8 }}>
                每次都默认生成并保存两份产物：总结笔记 + 书面原文（去口水、补标点、断句分段，信息不增删）。
                内容形态由模型按原文自适应，不用选类型、也不用管长短。
              </p>

              <div className="sub-head">转写策略</div>
              <p className="pb-caption" style={{ margin: '0 0 10px' }}>
                只影响本次任务；留空则跟随「设置 → 音频转写配置」的全局值。
              </p>
              <TranscribeOptions value={transcribe} onChange={setTranscribe} />

              <div className="sheet-foot">
                <span className="pb-caption">
                  默认：完整 · 跟随默认模型与全局转写策略。
                </span>
                <div className="flex items-center gap-3">
                  <button
                    type="button"
                    className="pb-btn pb-btn-outline pb-btn-sm"
                    onClick={() => {
                      setNoteDepth('standard')
                      setModelName('')
                      setTranscribe(DEFAULT_TRANSCRIBE_OPTIONS)
                    }}
                  >
                    恢复默认
                  </button>
                  <button
                    type="button"
                    className="pb-btn pb-btn-solid pb-btn-sm"
                    onClick={() => setDufaOpen(false)}
                  >
                    完成
                  </button>
                </div>
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}

export default InboxPage
