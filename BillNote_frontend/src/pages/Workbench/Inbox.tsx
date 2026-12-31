import { FC, CSSProperties, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import toast from 'react-hot-toast'
import { uploadFile } from '@/services/upload'
import {
  checkExtras,
  createPreset,
  listPresets,
  recommendPreset,
  type ExtrasCheckResult,
  type Preset,
  type PresetRecommend,
} from '@/services/preset'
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
import BatchSheet from '@/components/batch/BatchSheet'

/**
 * 书童 · 生成页（工作台首页），2.0 界面（D-14）。
 *
 * 版式顺序：一句提问 → 输入纸（平台 + 链接 + 唯一实心按钮）→ 预设行（预设下拉 + 说明 + 另存为预设 + 规则建议）
 * → 自定义要求框（extras，400ms 防抖红线检测）→ 读法一行（3 枚只读 chip + 单一「改读法」入口）
 * → 贴边状态条 → 最近整理完的。读法抽屉：当前预设条 + 详略 + 模型 + 输出项开关 + 转写兜底（默认折叠）。
 *
 * 提交、本地上传、重试的数据接线保持不变；预设改动只影响本次任务，不回写预设（D-14）。
 */

/** 输出项开关定义：label 为读法行 chip 文案，desc 为抽屉开关说明 */
const FORMAT_TOGGLES = [
  { key: 'toc', label: '目录', desc: '笔记开头生成章节目录' },
  { key: 'link', label: '原片定位', desc: '章节标题旁带 [mm:ss] 时间戳，点击跳原视频对应进度' },
  { key: 'screenshot', label: '原片截图', desc: '在 PPT、代码、图表等画面承载信息处插入视频截图' },
] as const

type FormatKey = (typeof FORMAT_TOGGLES)[number]['key']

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
  const [batchOpen, setBatchOpen] = useState(false)
  // 读法：详略 / 模型 / 输出项在抽屉改；内容形态 / 下载质量 / 视频理解沿用 1.0.6 定稿常量
  const noteStyleType: NoteStyleType = 'general'
  const [noteDepth, setNoteDepth] = useState<NoteDepth>('standard')
  const [modelName, setModelName] = useState('')
  const quality = 'medium' as const
  const videoUnderstand = false
  // FR-21：预设 + 自定义要求（extras）。预设 = 命名快照；改动只影响本次，不回写
  const [presets, setPresets] = useState<Preset[]>([])
  const [presetId, setPresetId] = useState<number | null>(null)
  const [fmtToc, setFmtToc] = useState(true)
  const [fmtLink, setFmtLink] = useState(true)
  const [fmtShot, setFmtShot] = useState(false)
  const [extras, setExtras] = useState('')
  const [guard, setGuard] = useState<ExtrasCheckResult | null>(null)
  const [reco, setReco] = useState<PresetRecommend | null>(null)
  const [saveOpen, setSaveOpen] = useState(false)
  const [saveName, setSaveName] = useState('')
  const [savingPreset, setSavingPreset] = useState(false)
  const [transcribeFold, setTranscribeFold] = useState(true)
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

  // FR-21：输出项派生为 format 列表；AI 总结沿用 1.0.6 常开，不暴露开关
  const formats: string[] = useMemo(
    () => [
      ...(fmtToc ? ['toc'] : []),
      ...(fmtLink ? ['link'] : []),
      ...(fmtShot ? ['screenshot'] : []),
      'summary',
    ],
    [fmtToc, fmtLink, fmtShot],
  )

  const currentPreset = useMemo(() => presets.find(p => p.id === presetId) || null, [presets, presetId])

  // 与预设（或无预设时的 1.0 默认）比较：cfg + extras 改了才算「已改动预设内容」；只改转写不算
  const presetDirty = useMemo(() => {
    const ref = currentPreset
    const refDepth = ref ? (ref.note_depth === 'brief' ? 'brief' : 'standard') : 'standard'
    const refModel = ref?.model_name || ''
    const refFmt = { toc: ref ? (ref.format || []).includes('toc') : true, link: ref ? (ref.format || []).includes('link') : true, shot: ref ? (ref.format || []).includes('screenshot') : false }
    const refExtras = ref?.extras || ''
    return (
      noteDepth !== refDepth ||
      modelName !== refModel ||
      fmtToc !== refFmt.toc ||
      fmtLink !== refFmt.link ||
      fmtShot !== refFmt.shot ||
      extras !== refExtras
    )
  }, [currentPreset, noteDepth, modelName, fmtToc, fmtLink, fmtShot, extras])

  const transcribeChanged =
    transcribe.transcriber_type !== DEFAULT_TRANSCRIBE_OPTIONS.transcriber_type ||
    transcribe.whisper_model_size !== DEFAULT_TRANSCRIBE_OPTIONS.whisper_model_size ||
    transcribe.whisper_device !== DEFAULT_TRANSCRIBE_OPTIONS.whisper_device ||
    transcribe.language !== DEFAULT_TRANSCRIBE_OPTIONS.language

  const loadPresets = async () => {
    try {
      const items = await listPresets()
      setPresets(items)
      // 恢复上次使用的预设；不在列表里（被删）则清空
      const savedId = Number(localStorage.getItem('pb_last_preset_id') || 0)
      setPresetId(prev => {
        const target = prev && items.some(p => p.id === prev) ? prev : savedId && items.some(p => p.id === savedId) ? savedId : null
        return target
      })
    } catch {
      /* 预设加载失败不阻塞主链路 */
    }
  }

  useEffect(() => {
    loadPresets()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const applyPreset = (preset: Preset | null) => {
    setPresetId(preset?.id ?? null)
    if (preset) localStorage.setItem('pb_last_preset_id', String(preset.id))
    setNoteDepth(preset?.note_depth === 'brief' ? 'brief' : 'standard')
    setModelName(preset?.model_name || '')
    setFmtToc(!!preset?.format?.includes('toc') || (!preset && true))
    setFmtLink(!!preset?.format?.includes('link') || (!preset && true))
    setFmtShot(!!preset?.format?.includes('screenshot'))
    setExtras(preset?.extras || '')
  }

  // 规则版推荐（不调 LLM）：换平台时刷新一次；只做高亮 + 一键采用
  useEffect(() => {
    let cancelled = false
    recommendPreset({ platform, last_used: presetId || undefined })
      .then(r => {
        if (!cancelled) setReco(r)
      })
      .catch(() => {})
    return () => {
      cancelled = true
    }
    // presetId 变化不重复刷新（避免选预设时抖动），只在换平台时算
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [platform])

  // FR-21 红线：extras 停止输入 400ms 后调 /api/extras/check；开关变化也复检
  useEffect(() => {
    const text = extras.trim()
    if (!text) {
      setGuard(null)
      return
    }
    const timer = setTimeout(() => {
      checkExtras(text, formats, noteDepth)
        .then(setGuard)
        .catch(() => setGuard(null))
    }, 400)
    return () => clearTimeout(timer)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [extras, fmtToc, fmtLink, fmtShot, noteDepth])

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
    // FR-21：红线 A 档在提交前再拦一次（服务端还会最终校验）
    if (guard?.level === 'block') {
      toast.error(guard.violations[0]?.hint || '自定义要求包含不可执行的指令，请修改后再提交')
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
          extras: extras.trim() || undefined,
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
      } else if (
        error?.response?.status === 422 ||
        error?.data?.code === 'EXTRAS_FORBIDDEN' ||
        String(error?.message || '').includes('EXTRAS_FORBIDDEN')
      ) {
        const violations: Array<{ hint?: string }> = error?.data?.violations || error?.response?.data?.detail?.violations || []
        toast.error(violations[0]?.hint || '自定义要求包含不可执行的指令，请修改后再提交')
      } else {
        toast.error(error?.msg || error?.message || '提交失败，请重试')
      }
    } finally {
      setSubmitting(false)
    }
  }

  const dufaChanged = presetDirty || transcribeChanged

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
            disabled={submitting || uploading || guard?.level === 'block'}
            title={guard?.level === 'block' ? '自定义要求包含不可执行的指令，先改一下再提交' : undefined}
          >
            {submitting ? '正在读…' : '开始读'}
          </button>
          <button
            type="button"
            className="pb-btn pb-btn-outline"
            onClick={() => setBatchOpen(true)}
            title="多行粘贴批量入队 / 收藏夹整批"
          >
            批量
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

        {/* FR-21 · 预设行：选中即回填全部配置；改动只影响本次，不回写预设 */}
        <div className="preset-row">
          <label htmlFor="pb-preset-sel">生成预设</label>
          <select
            id="pb-preset-sel"
            value={presetId ?? ''}
            onChange={e => {
              const id = Number(e.target.value) || null
              applyPreset(presets.find(p => p.id === id) || null)
            }}
            aria-label="生成预设"
          >
            <option value="">不使用预设</option>
            {presets.map(p => (
              <option key={p.id} value={p.id}>
                {p.name}
                {p.builtin ? '' : '（我的）'}
              </option>
            ))}
          </select>
          {currentPreset?.description && <span className="preset-desc">{currentPreset.description}</span>}
          <button type="button" className="pb-btn pb-btn-quiet pb-btn-sm" onClick={() => {
            setSaveName(currentPreset && presetDirty ? `${currentPreset.name} 副本` : currentPreset?.name || '')
            setSaveOpen(true)
          }}>
            另存为预设…
          </button>
          {presetDirty ? (
            <span className="reco-hint">
              已改动预设内容，仅本次生效
              <button
                type="button"
                className="pb-btn pb-btn-quiet pb-btn-sm"
                onClick={() => {
                  setSaveName('')
                  setSaveOpen(true)
                }}
              >
                另存为新预设
              </button>
            </span>
          ) : reco?.preset_name && reco.preset_id && reco.preset_id !== presetId ? (
            <span className="reco-hint">
              建议预设：「{reco.preset_name}」
              {reco.reason ? <span className="reco-why">{reco.reason}</span> : null}
              <button
                type="button"
                className="pb-btn pb-btn-quiet pb-btn-sm"
                onClick={() => applyPreset(presets.find(p => p.id === reco.preset_id) || null)}
              >
                采用
              </button>
            </span>
          ) : null}
        </div>

        {/* FR-21 · 自定义要求框（extras）：只能决定侧重点 / 受众 / 语气 / 追加小节 */}
        <div className="extras-box">
          <div className="extras-head">
            <label htmlFor="pb-extras">自定义要求（可选）</label>
            <span className={extras.length > 480 ? 'count near' : 'count'}>{extras.length}/500</span>
          </div>
          <textarea
            id="pb-extras"
            value={extras}
            maxLength={500}
            onChange={e => setExtras(e.target.value.slice(0, 500))}
            placeholder="例如：重点保留代码片段与命令；面向新手，术语第一次出现时用白话解释"
            rows={2}
          />
          <p className="extras-note">
            这里只能决定<b>侧重什么、讲给谁、用什么语气、追加什么小节</b>；章节结构、时间戳、截图由上面的详略与开关决定。
          </p>
          {guard?.level === 'block' && guard.violations.length > 0 && (
            <div className="guard-bar block" role="alert">
              <span>这句改不了结构：{guard.violations[0].hint}</span>
            </div>
          )}
          {guard && guard.level !== 'block' && guard.conflicts.length > 0 && (
            <div className="guard-bar warn" role="status">
              <span>
                你写的这句等于想
                {guard.conflicts[0].current ? '关掉' : '打开'}
                「{guard.conflicts[0].label}」——点下面直接改开关更快（坚持不改也能提交，以开关为准）。
              </span>
              <div className="actions">
                {guard.conflicts
                  .filter(c => c.switch !== '__structure__')
                  .map(c => (
                    <button
                      key={c.id}
                      type="button"
                      className="pb-btn pb-btn-outline pb-btn-sm"
                      onClick={() => {
                        if (c.switch === 'link') setFmtLink(!c.current)
                        if (c.switch === 'screenshot') setFmtShot(!c.current)
                        if (c.switch === 'toc') setFmtToc(!c.current)
                      }}
                    >
                      {c.current ? '去关掉' : '去打开'}「{c.label}」
                    </button>
                  ))}
              </div>
            </div>
          )}
          {guard?.level === 'ok' && guard.warnings.length > 0 && (
            <div className="guard-bar info" role="status">
              <span>{guard.warnings[0].hint}</span>
            </div>
          )}
        </div>

        {/* 读法一行：3 枚只读 chip + 单一「改读法」入口（D-14） */}
        <div className="dufa-row">
          <span className="dufa-summary">
            <span>
              详略 <b>{noteDepth === 'brief' ? '简略' : '完整'}</b>
            </span>
            <span className="sep">·</span>
            <span>
              模型 <b>{modelName || defaultModel?.model_name || '跟随默认'}</b>
              {!modelName && <i className="dufa-sub">默认</i>}
            </span>
            <span className="sep">·</span>
            <span>
              输出{' '}
              <b>
                {[fmtToc && '目录', fmtLink && '原片定位', fmtShot && '原片截图'].filter(Boolean).join(' · ') || '无'}
              </b>
            </span>
            {presetDirty && <span className="dufa-changed">已改</span>}
            {!presetDirty && transcribeChanged && <span className="dufa-changed">已改</span>}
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

        {/* 读法抽屉（D-14）：当前预设条 → 详略 → 模型 → 输出项 → 转写兜底（默认折叠）→ 吸底摘要与操作 */}
        {dufaOpen && (
          <div className="sheet" role="dialog" aria-modal="true" aria-label="读法">
            <div className="scrim" onClick={() => setDufaOpen(false)} />
            <div className="panel">
              <div className="panel-head">
                <div>
                  <h2 className="pb-title-m">读法</h2>
                  <p className="pb-caption">
                    只影响这一篇；改动即时生效到读法行，不回写预设。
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

              {/* 当前预设条：让用户先知道现在按哪套读 */}
              <div className="dufa-preset-bar">
                <span className="lb">当前预设</span>
                <b>{currentPreset?.name || '不使用预设（1.0 默认读法）'}</b>
                {presetDirty && <span className="dufa-changed">已改</span>}
                <button
                  type="button"
                  className="pb-btn pb-btn-quiet pb-btn-sm"
                  onClick={() => {
                    const ref = presetId ? presets.find(p => p.id === presetId) || null : null
                    applyPreset(ref)
                    setTranscribe(DEFAULT_TRANSCRIBE_OPTIONS)
                  }}
                >
                  恢复预设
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
                <p className="pb-caption">不选就跟随「设置 → 模型供应商」的默认模型。</p>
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

              <div className="sub-head">输出项</div>
              <p className="pb-caption" style={{ margin: '0 0 6px' }}>
                结构件只认这里的开关；「自定义要求」里写了相反的话，也以开关为准。
                {guard && guard.conflicts.length > 0 && (
                  <b className="switch-warn">（检测到冲突：开关说了算）</b>
                )}
              </p>
              <div className="fmt-rows">
                {FORMAT_TOGGLES.map(item => {
                  const on = item.key === 'toc' ? fmtToc : item.key === 'link' ? fmtLink : fmtShot
                  const setOn = (v: boolean) => {
                    if (item.key === 'toc') setFmtToc(v)
                    if (item.key === 'link') setFmtLink(v)
                    if (item.key === 'screenshot') setFmtShot(v)
                  }
                  return (
                    <label key={item.key} className="fmt-row">
                      <span className="fmt-text">
                        <span className="k">{item.label}</span>
                        <span className="d">{item.desc}</span>
                      </span>
                      <input
                        type="checkbox"
                        role="switch"
                        checked={on}
                        onChange={e => setOn(e.target.checked)}
                        aria-label={item.label}
                      />
                    </label>
                  )
                })}
              </div>

              <div className="sub-head">
                <button
                  type="button"
                  className="fold-toggle"
                  aria-expanded={!transcribeFold}
                  onClick={() => setTranscribeFold(v => !v)}
                >
                  转写兜底 {transcribeFold ? '▸' : '▾'}
                </button>
              </div>
              {transcribeFold ? (
                <p className="pb-caption" style={{ margin: 0 }}>
                  只在拿不到字幕、需要听音频时才用到；默认跟随全局配置，一般不用改。
                </p>
              ) : (
                <>
                  <p className="pb-caption" style={{ margin: '0 0 10px' }}>
                    FR-20 之后书童优先取字幕（人工 → 平台 AI → yt-dlp），只有整条字幕链都无果才会转写音频。
                    只影响本次任务；留空则跟随「设置 → 音频转写配置」的全局值。
                  </p>
                  <TranscribeOptions value={transcribe} onChange={setTranscribe} />
                </>
              )}

              <div className="sheet-foot">
                <span className="pb-caption dufa-live">
                  本次：{noteDepth === 'brief' ? '简略' : '完整'} ·{' '}
                  {modelName || defaultModel?.model_name || '默认模型'} ·{' '}
                  {[fmtToc && '目录', fmtLink && '原片定位', fmtShot && '原片截图'].filter(Boolean).join(' / ') || '无输出项'}
                  {transcribeChanged ? ' · 转写已覆盖' : ''}
                </span>
                <div className="flex items-center gap-3">
                  <button
                    type="button"
                    className="pb-btn pb-btn-outline pb-btn-sm"
                    onClick={() => {
                      const ref = presetId ? presets.find(p => p.id === presetId) || null : null
                      applyPreset(ref)
                      setTranscribe(DEFAULT_TRANSCRIBE_OPTIONS)
                    }}
                  >
                    恢复预设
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

        {/* FR-21 · 另存为预设弹窗 */}
        {saveOpen && (
          <div className="sheet" role="dialog" aria-modal="true" aria-label="另存为预设">
            <div className="scrim" onClick={() => setSaveOpen(false)} />
            <div className="panel mini">
              <div className="panel-head">
                <div>
                  <h2 className="pb-title-m">另存为预设</h2>
                  <p className="pb-caption">
                    把当前的详略、模型、输出项和自定义要求存成一套命名快照，下次一键套用。
                  </p>
                </div>
                <button
                  type="button"
                  className="pb-btn pb-btn-quiet pb-btn-sm"
                  onClick={() => setSaveOpen(false)}
                >
                  取消
                </button>
              </div>
              <div className="field">
                <label htmlFor="pb-save-preset-name">预设名称</label>
                <input
                  id="pb-save-preset-name"
                  value={saveName}
                  maxLength={20}
                  onChange={e => setSaveName(e.target.value)}
                  placeholder="如：课程精学"
                />
              </div>
              <div className="pb-save-summary pb-caption">
                {noteDepth === 'brief' ? '简略' : '完整'} ·{' '}
                {modelName || '默认模型'} ·{' '}
                {[fmtToc && '目录', fmtLink && '原片定位', fmtShot && '原片截图'].filter(Boolean).join(' / ') || '无输出项'}
                {extras.trim() ? ' · 含自定义要求' : ''}
              </div>
              <div className="sheet-foot">
                <span />
                <button
                  type="button"
                  className="pb-btn pb-btn-solid pb-btn-sm"
                  disabled={savingPreset || !saveName.trim()}
                  onClick={async () => {
                    setSavingPreset(true)
                    try {
                      const created = await createPreset({
                        name: saveName.trim(),
                        note_depth: noteDepth,
                        model_name: modelName || null,
                        format: formats.filter(f => f !== 'summary'),
                        extras: extras.trim(),
                      })
                      toast.success(`预设「${created.name}」已保存`)
                      setSaveOpen(false)
                      await loadPresets()
                      applyPreset(created)
                    } catch (error: any) {
                      toast.error(error?.msg || error?.message || '保存失败')
                    } finally {
                      setSavingPreset(false)
                    }
                  }}
                >
                  {savingPreset ? '保存中…' : '保存预设'}
                </button>
              </div>
            </div>
          </div>
        )}

        {/* FR-34 / FR-35 · 批量入队（多行粘贴 / 收藏夹整批） */}
        {batchOpen && <BatchSheet onClose={() => setBatchOpen(false)} />}
      </div>
    </div>
  )
}

export default InboxPage
