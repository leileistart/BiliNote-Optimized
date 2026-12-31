import type {
  DocumentListQuery,
  NoteSegment,
  NoteVersion,
  NoteViewTask,
  PageResult,
  TaskChapter,
  TaskListQuery,
  TaskStatusGroup,
  WorkspaceDocument,
  WorkspaceTask,
} from '@/types/workspace'
import { normalizeMediaType, resolveNoteStyleMeta } from '@/constant/note'
import { statusText, subText } from '@/lib/taskPhases'

/* ------------------------------------------------------------------ */
/* 基础工具                                                            */
/* ------------------------------------------------------------------ */

const firstString = (...values: unknown[]): string => {
  for (const v of values) {
    if (typeof v === 'string' && v.trim()) return v.trim()
    if (typeof v === 'number') return String(v)
  }
  return ''
}

const firstNumber = (...values: unknown[]): number | undefined => {
  for (const v of values) {
    if (typeof v === 'number' && Number.isFinite(v)) return v
    if (typeof v === 'string' && v.trim() && Number.isFinite(Number(v))) return Number(v)
  }
  return undefined
}

const boolValue = (...values: unknown[]): boolean => {
  for (const v of values) {
    if (typeof v === 'boolean') return v
    if (v === 1 || v === '1' || v === 'true') return true
    if (v === 0 || v === '0' || v === 'false') return false
  }
  return false
}

export const stripMarkdown = (markdown: string, maxLength = 160): string => {
  const plain = (markdown || '')
    .replace(/```[\s\S]*?```/g, ' ')
    .replace(/!\[[^\]]*\]\([^)]*\)/g, ' ')
    .replace(/\[([^\]]*)\]\([^)]*\)/g, '$1')
    .replace(/^>\s?/gm, '')
    .replace(/[#*_`~]+/g, '')
    .replace(/\|/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
  return plain.length > maxLength ? `${plain.slice(0, maxLength)}…` : plain
}

/* ------------------------------------------------------------------ */
/* 状态 / 平台 / 时间文案                                              */
/* ------------------------------------------------------------------ */

const STATUS_GROUP: Record<string, TaskStatusGroup> = {
  PENDING: 'queued',
  QUEUED: 'queued',
  WAITING: 'queued',
  WAIT: 'queued',
  RUNNING: 'running',
  PARSING: 'running',
  DOWNLOADING: 'running',
  TRANSCRIBING: 'running',
  SUMMARIZING: 'running',
  SAVING: 'running',
  PROCESSING: 'running',
  SUCCESS: 'success',
  COMPLETED: 'success',
  DONE: 'success',
  FAILED: 'failed',
  ERROR: 'failed',
  // 服务重启 / 结果文件缺失：可重试，按失败展示
  INTERRUPTED: 'failed',
  CANCELED: 'canceled',
  CANCELLED: 'canceled',
}

export const taskGroup = (status: string): TaskStatusGroup =>
  STATUS_GROUP[(status || '').toUpperCase()] ?? 'queued'

export const isActiveGroup = (group: TaskStatusGroup) => group === 'queued' || group === 'running'

const STATUS_LABEL: Record<TaskStatusGroup, string> = {
  queued: '排队中',
  running: '进行中',
  success: '已完成',
  failed: '失败',
  canceled: '已取消',
}

export const statusLabel = (group: TaskStatusGroup) => STATUS_LABEL[group]

/** 阶段文案与生成页 / 任务坞共用 @/lib/taskPhases，避免同一步在三处叫法不同。 */
export const stageLabel = (status: string, sub?: string) => {
  const mapped = subText(sub)
  if (mapped) return mapped
  if (sub && /[\u4e00-\u9fa5]/.test(sub)) return sub
  return statusText(status, sub || '处理中')
}

const PLATFORM_LABEL: Record<string, string> = {
  bilibili: '哔哩哔哩',
  youtube: 'YouTube',
  douyin: '抖音',
  kuaishou: '快手',
  xiaohongshu: '小红书',
  xiaoyuzhou: '小宇宙',
  local: '本地视频',
}

export const platformLabel = (platform?: string) =>
  PLATFORM_LABEL[(platform || '').toLowerCase()] || platform || '未知平台'

/** 平台徽标：纸墨语言里平台靠文字区分，不用高饱和色块。 */
export const platformClass = (_platform?: string) => 'pb-tag'

/** 任务状态徽标：只用纸墨语义色，避免同屏多色。 */
export const statusClass = (group: TaskStatusGroup) => {
  switch (group) {
    case 'queued': return 'pb-tag'
    case 'running': return 'pb-tag is-ink'
    case 'success': return 'pb-tag is-ok'
    case 'failed': return 'pb-tag is-danger'
    case 'canceled': return 'pb-tag'
  }
}

/**
 * 从整段分享文案里抽出真正的 http(s) 链接。
 * B站「【标题】 https://b23.tv/xxx」、抖音「0.74 复制打开抖音... https://v.douyin.com/xxx/ :9pm ...」
 * 直接全选复制时都带中文和口令；这里与后端 extract_video_url_from_text 口径一致，
 * 保证地址栏链接和分享文案两种粘贴方式都能正常识别。
 */
export const extractUrlFromText = (text: string): string => {
  const raw = String(text || '').trim()
  if (!raw) return ''
  const match = raw.match(/https?:\/\/[^\s<>"'，。；：！？（）【】《》、\u3000]+/)
  if (!match) return raw
  return match[0].replace(/[.,;:!?)\]}】》'"，。；：！？]+$/, '')
}

export const detectPlatform = (url: string): string => {
  const value = (url || '').toLowerCase().trim()
  if (!value) return ''
  if (/^(file:\/\/|\/|[a-z]:\\)/.test(value)) return 'local'
  if (/bilibili\.com|b23\.tv|bili2233\.cn/.test(value)) return 'bilibili'
  if (/youtube\.com|youtu\.be/.test(value)) return 'youtube'
  if (/douyin\.com|iesdouyin\.com/.test(value)) return 'douyin'
  if (/kuaishou\.com|chenzhongtech\.com/.test(value)) return 'kuaishou'
  if (/xiaohongshu\.com|xhslink\.com/.test(value)) return 'xiaohongshu'
  if (/xiaoyuzhoufm\.com|xiaoyuzhou\.com/.test(value)) return 'xiaoyuzhou'
  return ''
}

export const formatDateTime = (input?: string): string => {
  if (!input) return ''
  const date = new Date(input)
  if (Number.isNaN(date.getTime())) return input
  return date.toLocaleString('zh-CN', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  })
}

export const formatDuration = (seconds?: number): string => {
  if (!seconds || seconds <= 0) return ''
  const total = Math.round(seconds)
  const h = Math.floor(total / 3600)
  const m = Math.floor((total % 3600) / 60)
  const s = total % 60
  if (h > 0) return `${h}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`
  return `${m}:${String(s).padStart(2, '0')}`
}

/* ------------------------------------------------------------------ */
/* 响应归一化                                                          */
/* ------------------------------------------------------------------ */

const normalizeChapters = (raw: any): TaskChapter[] | undefined => {
  const source =
    raw?.chapters ??
    raw?.chapter_progress ??
    raw?.chapterProgress ??
    raw?.progress_detail?.chapters ??
    raw?.progress?.chapters ??
    raw?.sections

  if (Array.isArray(source)) {
    const list = source
      .map((item: any, i: number) => {
        if (item === null || item === undefined) return null
        if (typeof item !== 'object') return null
        return {
          index: firstNumber(item.index, item.chapter_index, item.chapter, item.no, item.id) ?? i + 1,
          total: firstNumber(item.total, item.chapter_total) ?? source.length,
          title: firstString(item.title, item.name, item.section_title) || undefined,
          status: firstString(item.status, item.state) || undefined,
          progress: firstNumber(item.progress, item.percent) ?? null,
        } as TaskChapter
      })
      .filter((v: TaskChapter | null): v is TaskChapter => Boolean(v))
    return list.length ? list : undefined
  }

  if (source && typeof source === 'object') {
    const current = firstNumber(source.current, source.index, source.chapter)
    if (current === undefined) return undefined
    return [
      {
        index: current,
        total: firstNumber(source.total) ?? undefined,
        title: firstString(source.title, source.name) || undefined,
        status: firstString(source.status, source.state) || undefined,
        progress: firstNumber(source.progress, source.percent) ?? null,
      },
    ]
  }
  return undefined
}

const normalizeSegments = (raw: any): NoteSegment[] => {
  const source = raw?.transcript?.segments ?? raw?.segments ?? raw?.transcript_segments
  if (!Array.isArray(source)) return []
  return source
    .map((s: any) => {
      const text = firstString(s?.text, s?.content)
      if (!text) return null
      return {
        start: firstNumber(s?.start, s?.start_time, s?.from) ?? 0,
        end: firstNumber(s?.end, s?.end_time, s?.to) ?? 0,
        text,
        speaker: firstString(s?.speaker) || undefined,
      } as NoteSegment
    })
    .filter((v: NoteSegment | null): v is NoteSegment => Boolean(v))
}

const normalizeVersions = (raw: any): NoteVersion[] | undefined => {
  const source = raw?.markdown
  if (!Array.isArray(source)) return undefined
  const versions = source
    .map((v: any, i: number) => {
      const content = firstString(v?.content, v?.markdown)
      if (!content) return null
      return {
        ver_id: firstString(v?.ver_id, v?.id) || `v-${i}`,
        content,
        style: firstString(v?.style),
        note_style_type: firstString(v?.note_style_type, v?.noteStyleType) || undefined,
        note_depth: firstString(v?.note_depth, v?.noteDepth) || undefined,
        model_name: firstString(v?.model_name, v?.model),
        created_at: firstString(v?.created_at, v?.createdAt),
      } as NoteVersion
    })
    .filter((v: NoteVersion | null): v is NoteVersion => Boolean(v))
  return versions.length ? versions : undefined
}

export const normalizeTask = (raw: any): WorkspaceTask | null => {
  if (!raw || typeof raw !== 'object') return null
  const id = firstString(raw.id, raw.task_id, raw.uuid)
  if (!id) return null
  const status = (firstString(raw.status, raw.state) || 'PENDING').toUpperCase()
  const audio = raw.audio_meta ?? raw.audioMeta ?? {}
  const events = Array.isArray(raw.events)
    ? raw.events
        .map((e: any) => {
          const message = firstString(e?.message, e?.msg)
          if (!message) return null
          return { ts: firstString(e?.ts, e?.time) || undefined, level: firstString(e?.level) || undefined, message }
        })
        .filter(Boolean)
    : undefined

  return {
    id,
    title:
      firstString(raw.title, raw.video_title, audio.title, raw.name) ||
      (id ? `任务 ${id.slice(0, 8)}` : '未命名任务'),
    platform: firstString(raw.platform, audio.platform),
    mediaType: normalizeMediaType(firstString(raw.media_type, raw.mediaType, raw.note_type)),
    status,
    group: taskGroup(status),
    stage: firstString(raw.stage, raw.phase) || stageLabel(status, firstString(raw.sub) || undefined),
    sub: firstString(raw.sub, raw.stage) || undefined,
    progress: firstNumber(raw.progress, raw.percent) ?? null,
    message: firstString(raw.message) || undefined,
    errorTitle: firstString(raw.error_title, raw.error?.title) || undefined,
    errorDetail: firstString(raw.error_detail, raw.error?.detail, raw.detail) || undefined,
    errorSuggestion: firstString(raw.error_suggestion, raw.error?.suggestion, raw.suggestion) || undefined,
    coverUrl: firstString(raw.cover_url, raw.cover, audio.cover_url) || undefined,
    // 后端 documents 表字段叫 source_url，tasks 里叫 video_url；两者都要认，
    // 否则阅读页拿不到原片地址，原文时间戳就无法生成跳转链接。
    videoUrl: firstString(raw.video_url, raw.source_url, raw.url, audio.url) || undefined,
    duration: firstNumber(raw.duration, audio.duration),
    createdAt: firstString(raw.created_at, raw.createdAt, raw.created) || new Date().toISOString(),
    updatedAt: firstString(raw.updated_at, raw.updatedAt) || undefined,
    chapters: normalizeChapters(raw),
    documentId: firstString(raw.document_id, raw.doc_id, raw.note_id) || undefined,
    events: events as WorkspaceTask['events'],
    formData: raw.form_data ?? raw.formData ?? raw.form ?? undefined,
    source: 'server',
  }
}

export const normalizeDocument = (raw: any): WorkspaceDocument | null => {
  if (!raw || typeof raw !== 'object') return null
  const id = firstString(raw.id, raw.document_id, raw.doc_id, raw.note_id, raw.task_id)
  if (!id) return null
  const audio = raw.audio_meta ?? raw.audioMeta ?? {}
  const versions = normalizeVersions(raw)
  const content =
    firstString(raw.content, raw.markdown, raw.note, raw.result?.markdown) ||
    (versions?.[0]?.content ?? '')
  const tagsSource = raw.tags ?? raw.tag_list ?? []
  const tags = Array.isArray(tagsSource)
    ? tagsSource.map((t: any) => firstString(t?.name, t)).filter(Boolean)
    : []

  return {
    id,
    taskId: firstString(raw.task_id) || undefined,
    title:
      firstString(raw.title, raw.video_title, audio.title, raw.name) ||
      (id ? `笔记 ${id.slice(0, 8)}` : '未命名笔记'),
    platform: firstString(raw.platform, audio.platform),
    mediaType: normalizeMediaType(firstString(raw.media_type, raw.mediaType, raw.note_type)),
    content,
    charCount: firstNumber(
      raw.char_count,
      raw.charCount,
      content ? content.replace(/\s/g, '').length : undefined,
    ),
    versions,
    summary:
      firstString(raw.summary, raw.abstract, raw.description, raw.snippet, raw.intro) ||
      (content ? stripMarkdown(content, 120) : undefined),
    coverUrl: firstString(raw.cover_url, raw.cover, audio.cover_url) || undefined,
    // 后端 documents 表字段叫 source_url，tasks 里叫 video_url；两者都要认，
    // 否则阅读页拿不到原片地址，原文时间戳就无法生成跳转链接。
    videoUrl: firstString(raw.video_url, raw.source_url, raw.url, audio.url) || undefined,
    duration: firstNumber(raw.duration, audio.duration),
    createdAt: firstString(raw.created_at, raw.createdAt, raw.created) || new Date().toISOString(),
    updatedAt: firstString(raw.updated_at, raw.updatedAt) || undefined,
    favorite: boolValue(raw.favorite, raw.is_favorite, raw.favorited, raw.starred),
    modelName: firstString(raw.model_name, raw.model) || undefined,
    providerId: firstString(raw.provider_id, raw.provider) || undefined,
    style: firstString(raw.style) || undefined,
    noteStyleType: firstString(raw.note_style_type, raw.noteStyleType) || undefined,
    noteDepth: firstString(raw.note_depth, raw.noteDepth) || undefined,
    verbatimContent: firstString(raw.verbatim_content, raw.verbatimContent) || undefined,
    verbatimStatus:
      firstString(raw.verbatim_status, raw.verbatimStatus) ||
      (raw.has_verbatim ? 'ok' : undefined),
    hasVerbatim: boolValue(raw.has_verbatim, Boolean(raw.verbatim_content)),
    verbatimWarnings: Array.isArray(raw.verbatim_warnings)
      ? raw.verbatim_warnings.map((item: any) => firstString(item)).filter(Boolean)
      : undefined,
    verbatimRatio: firstNumber(raw.verbatim_ratio),
    verbatimDegradedBlocks: Array.isArray(raw.verbatim_degraded_blocks)
      ? raw.verbatim_degraded_blocks.filter((item: any) => typeof item === 'number')
      : undefined,
    verbatimFilePath: firstString(raw.verbatim_file_path) || undefined,
    segments: normalizeSegments(raw),
    tags,
    // FR-25：合集联表（[{id,name}]）；后端字段名就是 collections
    collections: Array.isArray(raw.collections)
      ? raw.collections
          .map((c: any) =>
            typeof c === 'object' && c !== null
              ? { id: Number(c.id), name: firstString(c.name) || '' }
              : null,
          )
          .filter((c: { id: number; name: string } | null): c is { id: number; name: string } =>
            Boolean(c && c.id && c.name),
          )
      : undefined,
    source: 'server',
  }
}

export const extractPage = <T>(
  raw: any,
  normalize: (item: any) => T | null,
  page: number,
  pageSize: number,
): PageResult<T> => {
  const list = Array.isArray(raw)
    ? raw
    : raw?.items ?? raw?.list ?? raw?.records ?? raw?.results ?? raw?.rows ?? raw?.data ?? []
  const items = (Array.isArray(list) ? list : [])
    .map(normalize)
    .filter((v: T | null): v is T => Boolean(v))
  const total = firstNumber(raw?.total, raw?.count, raw?.total_count, raw?.pagination?.total) ?? items.length
  return { items, total, page, pageSize }
}

/* ------------------------------------------------------------------ */
/* 旧版本地历史兼容（zustand persist 'task-storage'）                  */
/* ------------------------------------------------------------------ */

export const legacyTaskToWorkspaceTask = (raw: any): WorkspaceTask | null => {
  if (!raw?.id) return null
  const status = (firstString(raw.status) || 'PENDING').toUpperCase()
  const audio = raw.audioMeta ?? {}
  return {
    id: String(raw.id),
    title: firstString(audio.title, raw.title) || '未命名笔记',
    platform: firstString(raw.platform, audio.platform, raw.formData?.platform),
    mediaType: normalizeMediaType(firstString(raw.formData?.note_type, raw.mediaType)),
    status,
    group: taskGroup(status),
    stage: stageLabel(status, firstString(raw.sub) || undefined),
    sub: firstString(raw.sub) || undefined,
    progress: firstNumber(raw.progress) ?? null,
    errorTitle: firstString(raw.errorTitle) || undefined,
    errorDetail: firstString(raw.errorDetail) || undefined,
    errorSuggestion: firstString(raw.errorSuggestion) || undefined,
    coverUrl: firstString(audio.cover_url) || undefined,
    videoUrl: firstString(raw.formData?.video_url) || undefined,
    duration: firstNumber(audio.duration),
    createdAt: firstString(raw.createdAt) || new Date().toISOString(),
    events: Array.isArray(raw.events)
      ? raw.events
          .map((e: any) => ({
            ts: firstString(e?.ts) || undefined,
            level: firstString(e?.level) || undefined,
            message: firstString(e?.message) || '',
          }))
          .filter((e: any) => e.message)
      : undefined,
    formData: raw.formData,
    source: 'local',
  }
}

export const legacyTaskToDocument = (raw: any): WorkspaceDocument | null => {
  if (!raw?.id) return null
  const audio = raw.audioMeta ?? {}
  const versions = normalizeVersions({ markdown: raw.markdown })
  const content =
    typeof raw.markdown === 'string'
      ? raw.markdown
      : versions?.[0]?.content ?? ''
  if (!content) return null
  return {
    id: String(raw.id),
    taskId: String(raw.id),
    title: firstString(audio.title, raw.title) || '未命名笔记',
    platform: firstString(raw.platform, audio.platform),
    mediaType: normalizeMediaType(firstString(raw.formData?.note_type, raw.mediaType)),
    content,
    versions,
    summary: stripMarkdown(content, 120),
    coverUrl: firstString(audio.cover_url) || undefined,
    videoUrl: firstString(raw.formData?.video_url) || undefined,
    duration: firstNumber(audio.duration),
    createdAt: firstString(raw.createdAt) || new Date().toISOString(),
    updatedAt: firstString(raw.createdAt) || undefined,
    favorite: false,
    modelName: firstString(raw.formData?.model_name) || undefined,
    providerId: firstString(raw.formData?.provider_id) || undefined,
    style: firstString(raw.formData?.style) || undefined,
    noteStyleType: firstString(raw.formData?.note_style_type) || undefined,
    noteDepth: firstString(raw.formData?.note_depth) || undefined,
    segments: normalizeSegments(raw),
    tags: [],
    source: 'local',
  }
}

/* ------------------------------------------------------------------ */
/* 文档 → 预览组件任务                                                  */
/* ------------------------------------------------------------------ */

export const documentToViewTask = (doc: WorkspaceDocument): NoteViewTask => ({
  id: doc.taskId || doc.id,
  markdown: doc.versions?.length ? doc.versions : doc.content,
  transcript: {
    full_text: doc.segments.map(s => s.text).join('\n'),
    language: '',
    raw: null,
    segments: doc.segments,
  },
  status: 'SUCCESS',
  audioMeta: {
    cover_url: doc.coverUrl || '',
    duration: doc.duration || 0,
    file_path: '',
    platform: doc.platform,
    raw_info: null,
    title: doc.title,
    video_id: '',
  },
  createdAt: doc.createdAt,
  platform: doc.platform,
  mediaType: doc.mediaType,
  verbatim:
    doc.verbatimContent || doc.verbatimStatus
      ? {
          status: doc.verbatimStatus || 'ok',
          markdown: doc.verbatimContent || '',
          // 有状态但没有正文：说明原文超过内联上限，只保存在服务端文件里
          markdown_omitted:
            !doc.verbatimContent && ['ok', 'partial'].includes(doc.verbatimStatus || ''),
          file: doc.verbatimFilePath || '',
          ratio: doc.verbatimRatio,
          degraded_blocks: doc.verbatimDegradedBlocks,
          qa: doc.verbatimWarnings?.length ? { warnings: doc.verbatimWarnings } : undefined,
        }
      : undefined,
  formData: {
    video_url: doc.videoUrl || '',
    platform: doc.platform,
    quality: 'medium',
    model_name: doc.modelName || '',
    provider_id: doc.providerId || '',
    style: doc.style || '',
    note_style_type: doc.noteStyleType,
    note_depth: doc.noteDepth,
  },
})

/* ------------------------------------------------------------------ */
/* 查询参数                                                            */
/* ------------------------------------------------------------------ */

export const rangeToDates = (range: DocumentListQuery['range']): { startDate?: string; endDate?: string } => {
  if (range === 'all') return {}
  const now = new Date()
  const end = now.toISOString()
  if (range === 'today') {
    const start = new Date(now.getFullYear(), now.getMonth(), now.getDate())
    return { startDate: start.toISOString(), endDate: end }
  }
  const days = range === '7d' ? 7 : 30
  const start = new Date(now.getTime() - days * 24 * 60 * 60 * 1000)
  return { startDate: start.toISOString(), endDate: end }
}

export const filterTasksLocally = (tasks: WorkspaceTask[], query: TaskListQuery): WorkspaceTask[] => {
  const keyword = (query.keyword || '').toLowerCase()
  const start = query.startDate ? new Date(query.startDate).getTime() : null
  const end = query.endDate ? new Date(query.endDate).getTime() : null
  return tasks.filter(task => {
    if (keyword && !`${task.title} ${task.platform}`.toLowerCase().includes(keyword)) return false
    if (query.platform && task.platform !== query.platform) return false
    if (query.status) {
      if (query.status === 'active' && !isActiveGroup(task.group)) return false
      if (query.status === 'failed' && task.group !== 'failed') return false
      if (!['active', 'failed'].includes(query.status) && task.status !== query.status) return false
    }
    const created = new Date(task.createdAt).getTime()
    if (!Number.isNaN(created)) {
      if (start !== null && created < start) return false
      if (end !== null && created > end) return false
    }
    return true
  })
}

export const filterDocumentsLocally = (
  documents: WorkspaceDocument[],
  query: DocumentListQuery,
): WorkspaceDocument[] => {
  const keyword = (query.keyword || '').toLowerCase()
  const { startDate } = rangeToDates(query.range)
  const start = startDate ? new Date(startDate).getTime() : null
  const filtered = documents.filter(doc => {
    if (keyword && !`${doc.title} ${doc.summary || ''} ${doc.tags.join(' ')}`.toLowerCase().includes(keyword))
      return false
    if (query.platform && doc.platform !== query.platform) return false
    if (query.favorite === true && !doc.favorite) return false
    if (query.noteStyleType || query.noteDepth) {
      const meta = resolveNoteStyleMeta({
        note_style_type: doc.noteStyleType,
        note_depth: doc.noteDepth,
        style: doc.style,
      })
      if (query.noteStyleType && meta.noteStyleType !== query.noteStyleType) return false
      if (query.noteDepth && meta.noteDepth !== query.noteDepth) return false
    }
    const created = new Date(doc.createdAt).getTime()
    if (start !== null && !Number.isNaN(created) && created < start) return false
    return true
  })
  if (!query.sort) return filtered

  // 后端接口未就绪时的降级排序：口径与服务端 sort 保持一致（没有时长排最后）
  const time = (doc: WorkspaceDocument) => {
    const value = new Date(doc.createdAt).getTime()
    return Number.isNaN(value) ? 0 : value
  }
  if (query.sort === 'created_asc') return filtered.sort((a, b) => time(a) - time(b))
  if (query.sort === 'created_desc') return filtered.sort((a, b) => time(b) - time(a))
  return filtered.sort((a, b) => {
    const da = a.duration || 0
    const db = b.duration || 0
    if (!da && !db) return time(b) - time(a)
    if (!da) return 1
    if (!db) return -1
    return query.sort === 'duration_desc' ? db - da : da - db
  })
}

/** 删除任务前的二次确认：明确只删任务记录与临时文件，不动笔记库 */
export const confirmDeleteTask = (title: string): boolean =>
  window.confirm(
    `确定删除「${title}」这条任务吗？\n仅删除这条任务记录与临时文件，不会删除笔记库里已生成的笔记。`,
  )
