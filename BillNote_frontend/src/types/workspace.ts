/** 工作台（收件箱 / 处理队列 / 笔记库）用到的领域类型。 */

export type TaskStatusGroup = 'queued' | 'running' | 'success' | 'failed' | 'canceled'

export type FilterRange = 'all' | 'today' | '7d' | '30d'

export type DataSource = 'server' | 'local'

/** 后端若返回章节级进度，前端统一归一化成这个结构展示。 */
export interface TaskChapter {
  index: number
  total?: number
  title?: string
  status?: string
  progress?: number | null
}

export interface WorkspaceTask {
  id: string
  title: string
  platform: string
  /** 内容形态：video / images / audio（后端 media_type，缺省不展示） */
  mediaType?: string
  status: string
  group: TaskStatusGroup
  /** 当前阶段中文文案（后端返回或前端按状态兜底） */
  stage?: string
  sub?: string
  progress?: number | null
  message?: string
  errorTitle?: string
  errorDetail?: string
  errorSuggestion?: string
  coverUrl?: string
  videoUrl?: string
  duration?: number
  createdAt: string
  updatedAt?: string
  chapters?: TaskChapter[]
  /** 任务成功后关联的笔记库文档 id（后端提供时用于「查看详情」跳转） */
  documentId?: string
  events?: Array<{ ts?: string; level?: string; message: string }>
  formData?: Record<string, any>
  source: DataSource
}

export interface NoteSegment {
  start: number
  end: number
  text: string
  speaker?: string
}

export interface NoteVersion {
  ver_id: string
  content: string
  style: string
  /** 笔记类型 / 深度（P1）；旧版本只有 style */
  note_style_type?: string
  note_depth?: string
  model_name: string
  created_at: string
}

/** 书面原文（第二份产出）：status=ok|partial|failed|skipped */
export interface VerbatimNote {
  status: string
  markdown?: string | null
  file?: string
  ratio?: number
  source_chars?: number
  output_chars?: number
  degraded_blocks?: number[]
  qa?: Record<string, any>
  error?: string | null
  retryable?: boolean
  reason?: string
  message?: string
  /** markdown 超过 200,000 字符时后端只写 file，这里标记「原文未内联」 */
  markdown_omitted?: boolean
}

export interface WorkspaceDocument {
  id: string
  /** 对应生成任务 id（RAG 问答按 task_id 建索引） */
  taskId?: string
  title: string
  platform: string
  /** 内容形态：video / images / audio */
  mediaType?: string
  content: string
  /** 非空白正文字数（列表接口下发 char_count；详情页可由 content 兜底计算） */
  charCount?: number
  /** 多版本笔记（后端提供 markdown 版本数组时） */
  versions?: NoteVersion[]
  summary?: string
  coverUrl?: string
  videoUrl?: string
  duration?: number
  createdAt: string
  updatedAt?: string
  favorite: boolean
  modelName?: string
  providerId?: string
  style?: string
  /** 笔记类型 / 深度（P1） */
  noteStyleType?: string
  noteDepth?: string
  /** 书面原文（笔记库详情页返回） */
  verbatimContent?: string
  verbatimStatus?: string
  /** 列表接口只给 has_verbatim，避免把整篇原文塞进列表响应 */
  hasVerbatim?: boolean
  /** 详情页额外返回：原文质量告警 / 保留率 / 降级块 / 文件路径 */
  verbatimWarnings?: string[]
  verbatimRatio?: number
  verbatimDegradedBlocks?: number[]
  verbatimFilePath?: string
  segments: NoteSegment[]
  tags: string[]
  /** FR-25：所属合集（后端 document_collections 联表返回） */
  collections?: Array<{ id: number; name: string }>
  source: DataSource
}

export interface PageResult<T> {
  items: T[]
  total: number
  page: number
  pageSize: number
}

export interface TaskListQuery {
  page: number
  pageSize: number
  keyword?: string
  platform?: string
  status?: string
  startDate?: string
  endDate?: string
}

/** 笔记库排序：与后端 /api/documents?sort= 取值一一对应 */
export type DocumentSort = 'created_desc' | 'created_asc' | 'duration_desc' | 'duration_asc'

export interface DocumentListQuery {
  page: number
  pageSize: number
  keyword?: string
  platform?: string
  favorite?: boolean
  range: FilterRange
  /** 笔记类型 / 深度，由服务端按老数据 style 兜底后过滤 */
  noteStyleType?: string
  noteDepth?: string
  sort?: DocumentSort
}

/** 现有预览组件（MarkdownViewer / TranscriptViewer）能直接消费的最小任务结构。 */
export interface NoteViewTask {
  id: string
  markdown: string | NoteVersion[]
  transcript: {
    full_text: string
    language: string
    raw?: any
    segments: NoteSegment[]
  }
  status: string
  audioMeta: {
    cover_url: string
    duration: number
    file_path: string
    platform: string
    raw_info: any
    title: string
    video_id: string
  }
  createdAt: string
  platform: string
  /** 内容形态：video / images / audio */
  mediaType?: string
  /** 书面原文：总结页与笔记库详情页共用 */
  verbatim?: VerbatimNote | null
  formData: {
    video_url: string
    link?: boolean
    screenshot?: boolean
    platform: string
    quality: string
    model_name: string
    provider_id: string
    style?: string
    note_style_type?: string
    note_depth?: string
  }
}
