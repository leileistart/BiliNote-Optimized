/**
 * 任务阶段与文案的唯一来源。
 *
 * 生成页进度条、任务坞（右下角悬浮）、生成历史、工作台队列都从这里取「现在在第几步 / 怎么说」，
 * 避免同一件事在三个地方各写一套中文（例如「转写文字」「转写中」「音频转录中」）。
 *
 * 四个真实加工阶段：下载 → 转写 → 总结 → 出稿；排队单独作为一种「还没开始」的状态存在，
 * 不占步骤条的一格。
 */
import type { Task } from '@/store/taskStore'

export type WorkStage = 'queued' | 'download' | 'transcribe' | 'summarize' | 'render'

export type StageKey = WorkStage | 'unknown'

/** 短标签：任务坞、历史列表、失败卡共用（下载 / 转写 / 总结 / 出稿）。 */
export const STAGE_LABEL: Record<StageKey, string> = {
  queued: '排队',
  download: '下载',
  transcribe: '转写',
  summarize: '总结',
  render: '出稿',
  unknown: '处理中',
}

/** 步骤条上的四个加工阶段（排队不占格）。 */
export const STAGE_FLOW: WorkStage[] = ['download', 'transcribe', 'summarize', 'render']

/** 后端 status 文件里的 sub 子状态 → 中文（与后端 note.py SUB 保持一致，另补书面原文键）。 */
export const SUB_TEXT: Record<string, string> = {
  URL_VALIDATING: '校验链接',
  TRANSCRIBER_READY_CHECK: '检查转写引擎',
  PLATFORM_PARSED: '已解析平台信息',
  IMAGES_PARSING: '解析图文笔记',
  IMAGES_READY: '图文配图已就绪',
  SUBTITLE_TRYING: '尝试抓取平台字幕',
  SUBTITLE_GOT: '已抓到平台字幕，跳过下载音频',
  SUBTITLE_MISSING: '平台无字幕，改取音频转写',
  VIDEO_FETCHING: '下载视频中',
  VIDEO_DONE: '视频下载完成',
  AUDIO_FETCHING: '下载音频中',
  AUDIO_DONE: '音频下载完成',
  MODEL_LOADING: '加载转写模型',
  TRANSCRIBING: '正在把声音转成文字',
  TRANSCRIBE_DONE: '转写完成',
  VERBATIM_CLEANING: '正在整理书面原文',
  LLM_CALLING: '调用模型写笔记',
  CHAPTER_PLANNING: '规划章节结构',
  CHAPTER_CARDS: '生成章节要点卡',
  THREADS_MERGING: '归并全局主线',
  NOTE_COMPOSING: '组织笔记成稿',
  QUALITY_CHECKING: '质量校验',
  LLM_MERGING: '合并分段笔记',
  SUMMARIZE_DONE: '笔记总结完成',
  WRITING_FILES: '保存笔记与原文文件',
  WRITING_DB: '写入笔记库',
  INDEXING_VECTOR: '建立检索索引',
  SAVING_DONE: '保存完成',
}

export const subText = (sub?: string | null): string | null => {
  if (!sub) return null
  const key = String(sub).trim()
  if (SUB_TEXT[key]) return SUB_TEXT[key]
  return /[一-龥]/.test(key) ? key : null
}

/**
 * 生成页状态条的人话五步（对应已确认的 1.0.6 界面稿）。
 * 依据真实的 status + sub 映射，不画假百分比：
 * - 0 找字幕或取视频：PARSING / DOWNLOADING
 * - 1 把声音变成文字：TRANSCRIBING
 * - 2 整理成书面原文：SUMMARIZING 且 sub = VERBATIM_CLEANING
 * - 3 提炼总结笔记：其余 SUMMARIZING / FORMATTING
 * - 4 存进笔记库：SAVING
 */
export interface GenStep {
  label: string
  detail: string
}

export const GEN_STEPS: GenStep[] = [
  {
    label: '找字幕或取视频',
    detail: '先看平台有没有现成字幕：有就直接拿文字、不下载音频；没有才取音视频准备转写。',
  },
  {
    label: '把声音变成文字',
    detail: '本地引擎在电脑上离线转写，在线引擎把音频交给转写接口；只产出原始文字。',
  },
  {
    label: '整理成书面原文',
    detail: '去掉口水、重复与语气词，补标点、断句分段，产出第一份「书面原文」（内容不增删）。',
  },
  {
    label: '提炼总结笔记',
    detail: '基于整理好的原文写总结笔记：流程保步骤、课程保知识点，产出第二份「笔记」。',
  },
  {
    label: '存进笔记库',
    detail: '两份产物一起保存进笔记库，之后可按「笔记 / 对照 / 原文」阅读与导出。',
  },
]

export const genStepIndex = (task: {
  status?: string | null
  sub?: string | null
  stage?: string | null
}): number => {
  const status = String(task.status || '').toUpperCase()
  const sub = String(task.sub || task.stage || '').trim()

  if (status === 'TRANSCRIBING') return 1
  if (status === 'SUMMARIZING' || status === 'FORMATTING') {
    if (sub.startsWith('VERBATIM')) return 2
    return 3
  }
  if (status === 'SAVING') return 4
  if (status === 'PARSING' || status === 'DOWNLOADING') return 0

  // RUNNING / PENDING 等泛化状态按子状态兜底
  if (sub === 'MODEL_LOADING' || sub === 'TRANSCRIBING' || sub === 'TRANSCRIBE_DONE') return 1
  if (sub.startsWith('VERBATIM')) return 2
  if (sub in SUB_TEXT && ['LLM_CALLING', 'CHAPTER_PLANNING', 'SUMMARIZE_DONE'].includes(sub)) return 3
  if (sub === 'WRITING_FILES' || sub === 'WRITING_DB' || sub === 'INDEXING_VECTOR') return 4
  return 0
}

/** 后端状态 / 阶段 → 加工阶段。run 等泛化状态归到排队，具体阶段看事件里的 phase。 */
export const PHASE_TO_STAGE: Record<string, WorkStage> = {
  PENDING: 'queued',
  QUEUED: 'queued',
  WAITING: 'queued',
  WAIT: 'queued',
  RUNNING: 'queued',
  PROCESSING: 'queued',
  PARSING: 'download',
  DOWNLOADING: 'download',
  TRANSCRIBING: 'transcribe',
  SUMMARIZING: 'summarize',
  FORMATTING: 'summarize',
  SAVING: 'render',
}

export const stageOfPhase = (phase?: string | null): WorkStage | null => {
  const key = String(phase || '').toUpperCase()
  return key ? (PHASE_TO_STAGE[key] ?? null) : null
}

const TERMINAL_PHASES = ['SUCCESS', 'FAILED', 'INTERRUPTED', 'CANCELLED', 'CANCELED']

/** 最后一条非终态日志的阶段：泛化状态（RUNNING）下用它判断真实进度。 */
const lastEventStage = (task: Pick<Task, 'events'>): WorkStage | null => {
  const events = task.events || []
  for (let i = events.length - 1; i >= 0; i -= 1) {
    const phase = events[i]?.phase
    if (phase && !TERMINAL_PHASES.includes(String(phase).toUpperCase())) {
      const stage = stageOfPhase(phase)
      if (stage && stage !== 'queued') return stage
    }
  }
  return null
}

/** 进行中任务当前所在阶段：具体状态优先，泛化状态回退到日志。 */
export const resolveRunningStage = (task: Pick<Task, 'status' | 'events'>): StageKey => {
  const direct = stageOfPhase(task.status)
  if (direct && direct !== 'queued') return direct
  return lastEventStage(task) ?? direct ?? 'queued'
}

/** 失败 / 中断时卡住的阶段：后端 phase 优先，其次最后一条业务日志，最后按状态兜底。 */
export const resolveFailureStage = (
  task: Pick<Task, 'status' | 'failedPhase' | 'events'>
): StageKey => {
  const explicit = stageOfPhase(task.failedPhase)
  if (explicit) return explicit
  const fromEvent = lastEventStage(task)
  if (fromEvent) return fromEvent
  return stageOfPhase(task.status) ?? 'unknown'
}

/** 状态 → 一句话状态（历史列表徽标、工作台队列徽标共用）。 */
export const STATUS_TEXT: Record<string, string> = {
  PENDING: '排队中',
  QUEUED: '排队中',
  WAITING: '排队中',
  WAIT: '排队中',
  RUNNING: '处理中',
  PROCESSING: '处理中',
  PARSING: '解析链接中',
  DOWNLOADING: '下载中',
  TRANSCRIBING: '转写中',
  SUMMARIZING: '总结中',
  FORMATTING: '总结中',
  SAVING: '出稿中',
  SUCCESS: '已完成',
  FAILED: '生成失败',
  INTERRUPTED: '已中断',
  CANCELLED: '已取消',
  CANCELED: '已取消',
}

export const statusText = (status?: string | null, fallback = '处理中') =>
  STATUS_TEXT[String(status || '').toUpperCase()] || fallback

/** 「现在在做什么」：按内容形态换词，图文没有音视频可下载、纯音频没有画面。 */
export const stageActionText = (stage: StageKey, mediaType?: string) => {
  switch (stage) {
    case 'download':
      return mediaType === 'images'
        ? '正在抓取图文…'
        : mediaType === 'audio'
          ? '正在获取音频…'
          : '正在下载音视频…'
    case 'transcribe':
      return mediaType === 'images' ? '正在整理文字…' : '正在转写文字…'
    case 'summarize':
      return '正在总结内容…'
    case 'render':
      return '正在保存笔记…'
    case 'queued':
      return '排队中，马上开始…'
    default:
      return '正在处理…'
  }
}

/** 步骤条上的阶段名：比短标签多一个字，读起来更像动作。 */
export const stageStepLabel = (stage: StageKey, mediaType?: string) => {
  switch (stage) {
    case 'download':
      return mediaType === 'images' ? '抓取图文' : mediaType === 'audio' ? '获取音频' : '下载音视频'
    case 'transcribe':
      return mediaType === 'images' ? '整理文字' : '转写文字'
    case 'summarize':
      return '总结内容'
    case 'render':
      return '保存笔记'
    case 'queued':
      return '排队等待'
    default:
      return '处理中'
  }
}

export interface TaskStageView {
  stage: StageKey
  /** 短标签：转写 */
  stageLabel: string
  /** 步骤条文字：转写文字 */
  stepLabel: string
  /** 现在在做什么：正在转写文字… */
  text: string
  /** 步骤条第几格（0..3）；排队 / 未知都落在第一格 */
  index: number
  progress: number | null
}

/**
 * 任务 → 统一的阶段视图。
 * 失败 / 中断取「卡在哪一步」，其余取当前正在做的阶段。
 */
export const getTaskStageView = (
  task: Pick<Task, 'status' | 'failedPhase' | 'events' | 'mediaType' | 'progress'>
): TaskStageView => {
  const failed = ['FAILED', 'INTERRUPTED', 'CANCELLED', 'CANCELED'].includes(
    String(task.status || '').toUpperCase()
  )
  const stage = failed ? resolveFailureStage(task as Task) : resolveRunningStage(task as Task)
  const index = stage === 'unknown' ? 0 : Math.max(0, STAGE_FLOW.indexOf(stage as WorkStage))
  const progress =
    typeof task.progress === 'number' && Number.isFinite(task.progress)
      ? Math.max(0, Math.min(100, Math.round(task.progress)))
      : null

  return {
    stage,
    stageLabel: STAGE_LABEL[stage],
    stepLabel: stageStepLabel(stage, task.mediaType),
    text: stageActionText(stage, task.mediaType),
    index,
    progress,
  }
}

/** 秒数差额：给了 ISO 时间就返回经过的秒数，解析失败返回 null。 */
export const secondsSince = (iso?: string | null, now = Date.now()): number | null => {
  if (!iso) return null
  const time = new Date(iso).getTime()
  if (Number.isNaN(time)) return null
  return Math.max(0, Math.floor((now - time) / 1000))
}
