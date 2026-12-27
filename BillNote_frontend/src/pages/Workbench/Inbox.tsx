import { FC, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import toast from 'react-hot-toast'
import { uploadFile } from '@/services/upload'
import { useModelStore } from '@/store/modelStore'
import { useWorkspaceStore } from '@/store/workspaceStore'
import { useWorkspacePolling } from '@/hooks/useWorkspace'
import { detectPlatform, formatDateTime, isActiveGroup, stageLabel } from '@/lib/workspace'
import { STAGE_FLOW, STAGE_LABEL, stageOfPhase } from '@/lib/taskPhases'
import { STALL_THRESHOLD_SECONDS } from '@/lib/taskFailure'
import { videoPlatforms } from '@/constant/note'
import { STORAGE_KEYS } from '@/lib/brand'
import {
  noteDepths,
  noteFormats,
  noteStyleTypeLabel,
  noteStyleTypes,
  type NoteDepth,
  type NoteStyleType,
} from '@/constant/note'
import type { WorkspaceDocument, WorkspaceTask } from '@/types/workspace'
import TranscribeOptions, {
  DEFAULT_TRANSCRIBE_OPTIONS,
  type TranscribeOptionsValue,
} from '@/components/TranscribeOptions'

/**
 * 书童 · 生成页（工作台首页）。
 *
 * 版式按 docs/pageboy-ui-handoff.md 3.1 与已验收的静态稿 pageboy-ui-preview-v2：
 * 一句提问 → 输入纸（平台 + 链接 + 唯一的墨色按钮）→ 读法一行（参数收进抽屉）
 * → 正在整理（左缘 1px 朱线表示进度，不用横向进度条）→ 最近整理完的。
 *
 * 提交、转写策略、上传、失败重试的数据接线与改造前完全一致，只换了呈现。
 */

/** 时长 → mm:ss（等宽数字由 .pb-num 负责） */
const fmtDuration = (sec?: number | null) => {
  if (!sec || !Number.isFinite(sec) || sec <= 0) return null
  const m = Math.floor(sec / 60)
  const s = Math.floor(sec % 60)
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`
}

/** 卡片元信息：写转换结果，不写形容词（spec 1.2） */
const cardStat = (doc: WorkspaceDocument) => {
  const dur = fmtDuration(doc.duration)
  const chars = doc.content ? doc.content.replace(/\s/g, '').length : 0
  if (dur && chars) return `${dur} → ${chars.toLocaleString('en-US')} 字`
  if (chars) return `${chars.toLocaleString('en-US')} 字`
  return formatDateTime(doc.createdAt)
}

/** 已等待秒数 → 人话（旧版 TaskProgress 的「已等待」口径） */
const fmtElapsed = (sec: number) => {
  if (sec < 60) return `${sec} 秒`
  const m = Math.floor(sec / 60)
  const s = sec % 60
  return s > 0 ? `${m} 分 ${s} 秒` : `${m} 分钟`
}

const TaskCard: FC<{ task: WorkspaceTask; onOpenQueue: () => void }> = ({ task, onOpenQueue }) => {
  const stage = stageOfPhase(task.status)
  const stageIdx = stage ? STAGE_FLOW.indexOf(stage) : -1
  const stageText = stageLabel(task.status, task.sub) || task.stage || '处理中'
  const pct =
    typeof task.progress === 'number' && Number.isFinite(task.progress)
      ? Math.max(0, Math.min(100, Math.round(task.progress)))
      : null

  // 执行期详细信息：当前动作 / 已等待时长 / 卡住提示 / 章节进度 / 折叠执行日志
  // 这些在书童 v2 改版时被省略，现按旧版 TaskProgress 口径找回，沿用纸墨样式。
  const [showLog, setShowLog] = useState(true)
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [])

  const createdMs = new Date(task.createdAt).getTime()
  const heartbeatMs = new Date(task.updatedAt || task.createdAt).getTime()
  const elapsed = Number.isFinite(createdMs) ? Math.max(0, Math.floor((now - createdMs) / 1000)) : 0
  const silent = Number.isFinite(heartbeatMs) ? Math.max(0, Math.floor((now - heartbeatMs) / 1000)) : 0
  const threshold = STALL_THRESHOLD_SECONDS[stage || 'unknown'] ?? 120
  const stalled = silent > threshold
  const events = task.events || []
  const chapters = task.chapters || []
  const currentChapter = chapters.length > 0 ? chapters[chapters.length - 1] : null
  const currentText = task.message || task.stage || stageText

  return (
    <div className="task-card">
      {/* 朱线：高度 = 进度百分比；进度未知时只有轨道，不画假进度 */}
      <span className="zhu-track" />
      {pct !== null && <span className="zhu" style={{ height: `${pct}%` }} />}
      <div className="task-top">
        <span className="task-now">{task.title}</span>
        <span className="pb-meta pb-num">
          {pct !== null ? `${pct}% · ` : ''}
          {stageText}
        </span>
      </div>
      <div className="task-now-line">
        <span className="msg">{currentText}</span>
        <span className="pb-num wait">已等待 {fmtElapsed(elapsed)}</span>
      </div>
      <div className="task-steps">
        {STAGE_FLOW.map((key, index) => (
          <span
            key={key}
            className="task-step"
            data-state={index < stageIdx ? 'done' : index === stageIdx ? 'now' : 'wait'}
          >
            <span className="dot" />
            {STAGE_LABEL[key]}
          </span>
        ))}
      </div>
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
          卡在「{stageText}」，已 {fmtElapsed(silent)} 无新进展（阈值 {threshold} 秒）；可能仍在慢慢处理，可继续等或到处理队列重试。
        </p>
      )}
      <div className="log">
        <button type="button" className="hd" onClick={() => setShowLog(v => !v)}>
          <span>执行日志{events.length > 0 ? `（${events.length}）` : ''}</span>
          <span className="pb-caption">{showLog ? '收起 ▴' : '展开 ▾'}</span>
        </button>
        {showLog && (
          <div className="bd">
            {events.length === 0 ? (
              <div>暂无日志，等待后端推送…</div>
            ) : (
              events.map((ev, index) => (
                <div key={`${ev.ts}-${index}`}>
                  <span className="pb-num">
                    {ev.ts ? formatDateTime(ev.ts).split(' ').pop() : '--:--:--'}
                  </span>
                  {'  '}
                  {ev.message}
                </div>
              ))
            )}
          </div>
        )}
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

const FailCard: FC<{
  task: WorkspaceTask
  onRetry: () => void
  onOpenQueue: () => void
}> = ({ task, onRetry, onOpenQueue }) => {
  const stageText = stageLabel(task.status, task.sub) || task.stage || '处理中'
  const kept = task.documentId ? '已经生成的笔记仍在笔记库里' : '任务记录与执行日志'
  return (
    <div className="fail-card">
      <h2>{task.errorTitle || '这次没整理成。'}</h2>
      <p className="pb-caption" style={{ marginTop: 8 }}>
        卡在「{stageText}」阶段 · <span className="code">{task.status}</span>
      </p>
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
        {task.errorSuggestion && (
          <div className="fail-sec">
            <div className="lb">下一步</div>
            <p>{task.errorSuggestion}</p>
          </div>
        )}
      </div>
      <div className="fail-actions">
        <button type="button" className="pb-btn pb-btn-outline" onClick={onRetry}>
          重试
        </button>
        <button type="button" className="pb-btn pb-btn-quiet" onClick={onOpenQueue}>
          查看失败卡与日志
        </button>
      </div>
    </div>
  )
}

const InboxPage: FC = () => {
  const navigate = useNavigate()
  const [url, setUrl] = useState('')
  const [platform, setPlatform] = useState('bilibili')
  const [submitting, setSubmitting] = useState(false)
  const [uploading, setUploading] = useState(false)
  const [lastTaskId, setLastTaskId] = useState<string | null>(null)
  const [dufaOpen, setDufaOpen] = useState(false)
  // 读法：与原「生成」页表单同一套字段，缺省值按 handoff（通用 / 标准 / 目录 + 要点总结）
  const [noteStyleType, setNoteStyleType] = useState<NoteStyleType>('general')
  const [noteDepth, setNoteDepth] = useState<NoteDepth>('standard')
  const [formats, setFormats] = useState<string[]>(['toc', 'summary'])
  const [modelName, setModelName] = useState('')
  const [quality, setQuality] = useState<'fast' | 'medium' | 'slow'>('medium')
  const [videoUnderstand, setVideoUnderstand] = useState(false)
  const [extras, setExtras] = useState('')
  // 与生成页共用 DEFAULT_TRANSCRIBE_OPTIONS：默认跟随全局，不会静默改写用户设置
  const [transcribe, setTranscribe] = useState<TranscribeOptionsValue>(DEFAULT_TRANSCRIBE_OPTIONS)
  const fileInputRef = useRef<HTMLInputElement>(null)

  const tasks = useWorkspaceStore(state => state.tasks)
  const documents = useWorkspaceStore(state => state.documents)
  const documentsTotal = useWorkspaceStore(state => state.documentsTotal)
  const taskError = useWorkspaceStore(state => state.taskError)
  const refreshTasks = useWorkspaceStore(state => state.refreshTasks)
  const submitToInbox = useWorkspaceStore(state => state.submitToInbox)
  const retryTask = useWorkspaceStore(state => state.retryTask)

  const modelList = useModelStore(state => state.modelList)
  const loadEnabledModels = useModelStore(state => state.loadEnabledModels)

  useWorkspacePolling(3000)

  useEffect(() => {
    loadEnabledModels()
    refreshTasks({ page: 1, pageSize: 50, keyword: undefined, platform: undefined, status: undefined })
  }, [loadEnabledModels, refreshTasks])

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

  const activeTasks = useMemo(
    () => tasks.filter(task => isActiveGroup(task.group)).slice(0, 6),
    [tasks],
  )
  const failedTasks = useMemo(() => tasks.filter(task => task.group === 'failed').slice(0, 6), [tasks])

  // 最近整理完的：首屏直接能看到刚加工出来的笔记
  const recentDocuments = useMemo(
    () =>
      [...documents]
        .sort((a, b) => new Date(b.createdAt).getTime() - new Date(a.createdAt).getTime())
        .slice(0, 4),
    [documents],
  )

  const handleUrlChange = (value: string) => {
    setUrl(value)
    const detected = detectPlatform(value)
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
      toast.success('视频已上传，确认后加入队列')
    } catch (error: any) {
      toast.error(error?.msg || error?.message || '上传失败，请重试')
    } finally {
      setUploading(false)
    }
  }

  const handleSubmit = async () => {
    const value = url.trim()
    if (!value) {
      toast.error(platform === 'local' ? '请先选择本地视频' : '请先粘贴视频链接')
      return
    }
    if (!defaultModel) {
      toast.error('还没有可用模型，请先到「设置 → 模型供应商」添加')
      return
    }
    setSubmitting(true)
    try {
      const chosen = modelName ? modelList.find(m => m.model_name === modelName) : undefined
      const taskId = await submitToInbox({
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
      setLastTaskId(taskId)
      setUrl('')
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

  const latest = recentDocuments[0]
  const latestDur = latest ? fmtDuration(latest.duration) : null
  const latestChars = latest?.content ? latest.content.replace(/\s/g, '').length : 0

  return (
    <div className="h-full overflow-y-auto px-4 pb-24 sm:px-6">
      <div className="pb-gen">
        {/* 首屏第一行是事实句；有笔记才给数字，没有就不硬凑 */}
        {latest && latestDur && latestChars > 0 && (
          <p className="pb-eyebrow">
            {latestDur} → {latestChars.toLocaleString('en-US')} 字
          </p>
        )}
        <h1 className="gen-lede">链接放这儿，笔记随后就到。</h1>
        <p className="gen-sub">
          书童把音视频读成两份文本：笔记，和去口水的书面原文。转写只在需要核对时才露脸。
        </p>

        {/* 输入纸：全页唯一的实心按钮 */}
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
                  : '本地视频：拖拽到这里，或点右侧选择文件，上传后自动填入链接栏'}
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
              accept="video/*"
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
        {lastTaskId && (
          <div className="notice info">
            <span>已加入队列。进度在下面的「正在整理」里，也可以打开处理队列看完整阶段。</span>
            <button
              type="button"
              className="pb-btn pb-btn-outline pb-btn-sm"
              onClick={() => navigate('/queue')}
            >
              打开队列
            </button>
          </div>
        )}
        {taskError && !tasks.length && (
          <div className="notice info">
            <span>{taskError}</span>
          </div>
        )}

        {/* 读法一行：参数不铺开，点胶囊或「改」进抽屉 */}
        <div className="dufa-row">
          <button type="button" className="pill" onClick={() => setDufaOpen(true)}>
            风格 <b>{noteStyleTypeLabel(noteStyleType) || '通用笔记'}</b>
          </button>
          <button type="button" className="pill" onClick={() => setDufaOpen(true)}>
            模型 <b>{modelName || defaultModel?.model_name || '未配置'}</b>
          </button>
          <button type="button" className="pill" onClick={() => setDufaOpen(true)}>
            格式{' '}
            <b>
              {formats.length
                ? noteFormats
                    .filter(f => formats.includes(f.value))
                    .map(f => (f.value === 'summary' ? '要点总结' : f.label))
                    .join(' + ')
                : '仅正文'}
            </b>
          </button>
          <button
            type="button"
            className="pb-btn pb-btn-quiet"
            onClick={() => setDufaOpen(true)}
          >
            改
          </button>
        </div>

        {/* 正在整理：状态与成果分开，任务不进笔记库 */}
        <div className="section-head">
          <h2>正在整理</h2>
          <span className="pb-micro">状态与成果分开：任务不进笔记库</span>
        </div>
        {activeTasks.length === 0 ? (
          <div className="idle-card">
            <p className="pb-read">现在没有在读的内容。</p>
            <p className="pb-caption">
              粘贴链接，或在「平台」里选「本地视频」上传音视频，就能开始。笔记和原文会分开保存，转写默认不露脸。
            </p>
          </div>
        ) : (
          activeTasks.map(task => (
            <TaskCard key={task.id} task={task} onOpenQueue={() => navigate('/queue')} />
          ))
        )}

        {/* 需要处理：失败卡只说事实、原因、下一步；不出现朱线 */}
        {failedTasks.length > 0 && (
          <>
            <div className="section-head">
              <h2>需要处理</h2>
              <span className="pb-micro">失败任务不进笔记库，可单独重试</span>
            </div>
            {failedTasks.map(task => (
              <FailCard
                key={task.id}
                task={task}
                onRetry={() => retryTask(task.id)}
                onOpenQueue={() => navigate('/queue')}
              />
            ))}
          </>
        )}

        {/* 最近整理完的 */}
        <div className="section-head">
          <h2>最近整理完的</h2>
          <span className="pb-micro">按整理完的时间排</span>
        </div>
        {recentDocuments.length === 0 ? (
          <div className="idle-card">
            <p className="pb-read">还没有笔记。0 篇。</p>
            <p className="pb-caption">贴一条链接，整理完成后会出现在这里。</p>
          </div>
        ) : (
          <>
            <div className="recent-grid">
              {recentDocuments.map((doc, index) => (
                <button
                  key={doc.id}
                  type="button"
                  className="recent-card"
                  onClick={() => navigate(`/library/${doc.id}`)}
                >
                  <div className="thumb">
                    <span className="idx">{String(index + 1).padStart(2, '0')}</span>
                  </div>
                  <div className="recent-body">
                    <div className="tt">{doc.title}</div>
                    <div className="st">{cardStat(doc)}</div>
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

        {/* 读法抽屉：只影响这一篇；留空的项跟随「设置」里的全局值 */}
        {dufaOpen && (
          <div className="sheet">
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

              <div className="sub-head">笔记类型</div>
              <div className="choice-grid">
                {noteStyleTypes.map(item => (
                  <button
                    key={item.value}
                    type="button"
                    className="choice"
                    aria-pressed={noteStyleType === item.value}
                    onClick={() => setNoteStyleType(item.value)}
                  >
                    <div className="k">{item.label}</div>
                    <div className="d">{item.desc}</div>
                  </button>
                ))}
              </div>

              <div className="sub-head">笔记深度</div>
              <div className="choice-grid one">
                {noteDepths.map(item => (
                  <button
                    key={item.value}
                    type="button"
                    className="choice"
                    aria-pressed={noteDepth === item.value}
                    onClick={() => setNoteDepth(item.value)}
                  >
                    <div className="k">{item.label}</div>
                    <div className="d">{item.range}</div>
                  </button>
                ))}
              </div>
              <p className="pb-caption" style={{ marginTop: 8 }}>
                深度只管写多细，缺省按「标准」，不受长视频质量档影响。
              </p>

              <div className="sub-head">笔记内容</div>
              <div className="opt-row">
                {noteFormats.map(item => {
                  const on = formats.includes(item.value)
                  return (
                    <button
                      key={item.value}
                      type="button"
                      className="choice"
                      aria-pressed={on}
                      onClick={() =>
                        setFormats(prev =>
                          on ? prev.filter(v => v !== item.value) : [...prev, item.value],
                        )
                      }
                    >
                      <div className="k">{item.value === 'summary' ? '要点总结' : item.label}</div>
                    </button>
                  )
                })}
              </div>
              <p className="pb-caption" style={{ marginTop: 8 }}>
                「原片截图」的张数随深度自动控制：精简 0 张 / 标准 6 张 / 详细 12 张。
              </p>

              <div className="sub-head">长视频质量档</div>
              <div className="choice-grid one">
                {[
                  { value: 'fast', label: '快速', desc: '章节卡切得粗' },
                  { value: 'medium', label: '均衡', desc: '默认' },
                  { value: 'slow', label: '精细', desc: '多调一次模型' },
                ].map(item => (
                  <button
                    key={item.value}
                    type="button"
                    className="choice"
                    aria-pressed={quality === item.value}
                    onClick={() => setQuality(item.value as 'fast' | 'medium' | 'slow')}
                  >
                    <div className="k">{item.label}</div>
                    <div className="d">{item.desc}</div>
                  </button>
                ))}
              </div>
              <p className="pb-caption" style={{ marginTop: 8 }}>
                只决定长视频章节卡怎么切、要不要多调一次模型；不会改变笔记深度。
              </p>

              <div className="sub-head">视频理解</div>
              <div className="opt-row">
                <button
                  type="button"
                  className="choice"
                  aria-pressed={videoUnderstand}
                  onClick={() => setVideoUnderstand(v => !v)}
                >
                  <div className="k">让模型看关键帧</div>
                  <div className="d">截取关键帧交给多模态模型，会增加耗时与费用</div>
                </button>
              </div>

              <div className="sub-head">转写策略</div>
              <p className="pb-caption" style={{ margin: '0 0 10px' }}>
                只影响本次任务；留空则跟随「设置 → 音频转写配置」的全局值。改引擎不会改笔记风格。
              </p>
              <TranscribeOptions value={transcribe} onChange={setTranscribe} />

              <div className="sub-head">备注</div>
              <div className="field">
                <input
                  type="text"
                  value={extras}
                  onChange={e => setExtras(e.target.value)}
                  placeholder="会追加到提示词末尾"
                  aria-label="备注"
                />
              </div>

              <div className="sheet-foot">
                <span className="pb-caption">
                  默认值：通用笔记 · 标准 · 目录 + 要点总结 · 均衡 · 视频理解关闭。
                </span>
                <div className="flex items-center gap-3">
                  <button
                    type="button"
                    className="pb-btn pb-btn-outline pb-btn-sm"
                    onClick={() => {
                      setNoteStyleType('general')
                      setNoteDepth('standard')
                      setFormats(['toc', 'summary'])
                      setModelName('')
                      setQuality('medium')
                      setVideoUnderstand(false)
                      setExtras('')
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
