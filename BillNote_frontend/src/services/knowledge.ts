import request from '@/utils/request'

/** 知识库配置：对应 GET /api/knowledge/config */
export interface KnowledgeConfig {
  /** 总开关：关闭后自动导出、webhook、定时简报全部暂停 */
  enabled: boolean
  /** Obsidian vault 的绝对路径 */
  vault_path: string
  /** vault 内的目标文件夹（相对路径） */
  target_folder: string
  /** 笔记生成完成后自动导出到 vault */
  auto_export: boolean
  /** 导出成功后是否通知 webhook */
  webhook_enabled: boolean
  webhook_url: string
  /** 每日简报生成时间，HH:mm */
  daily_briefing_time: string
  /** 每周回顾的星期：0=周日，1=周一 …… 6=周六 */
  weekly_review_day: number
  /** 每周回顾生成时间，HH:mm */
  weekly_review_time: string
}

export const DEFAULT_KNOWLEDGE_CONFIG: KnowledgeConfig = {
  enabled: true,
  vault_path: '',
  target_folder: 'BiliNote/Inbox',
  auto_export: true,
  webhook_enabled: false,
  webhook_url: '',
  daily_briefing_time: '21:30',
  weekly_review_day: 0,
  weekly_review_time: '20:00',
}

export type ExportStatus = 'success' | 'conflict' | 'failed'

/** 一条导出记录：对应 GET /api/knowledge/exports 的元素 */
export interface ExportRecord {
  id: string
  document_id: string
  title?: string | null
  /** 写入 vault 的完整文件路径 */
  file_path: string
  status: ExportStatus
  /** 失败原因（仅 status=failed 时有值） */
  error?: string | null
  /** 导出时间，ISO 字符串 */
  exported_at: string
}

export type BriefingStatus = 'ready' | 'generating' | 'failed'

/** 今日简报：对应 GET /api/knowledge/briefing */
export interface Briefing {
  /** 简报对应日期，YYYY-MM-DD */
  date: string
  status: BriefingStatus
  /** Markdown 正文 */
  content?: string | null
  /** 写入 vault 的文件路径 */
  file_path?: string | null
  /** 后端可直接给出 obsidian:// 打开链接；缺省时前端用 file_path 拼 */
  obsidian_uri?: string | null
  generated_at?: string | null
  error?: string | null
}

export interface PathTestResult {
  ok: boolean
  /** 后端返回的中文提示，失败时直接展示 */
  message: string
}

export const getKnowledgeConfig = async (): Promise<KnowledgeConfig> => {
  const data = await request.get('/knowledge/config', { suppressToast: true })
  return { ...DEFAULT_KNOWLEDGE_CONFIG, ...(data || {}) }
}

export const updateKnowledgeConfig = async (
  config: KnowledgeConfig,
): Promise<KnowledgeConfig> => {
  const data = await request.put('/knowledge/config', config)
  return { ...DEFAULT_KNOWLEDGE_CONFIG, ...(data || {}) }
}

// 响应拦截器已把 { code, msg, data } 解包成 data 返回，这里的类型断言只是为了拿到业务结构
const read = <T>(requestPromise: Promise<unknown>): Promise<T> => requestPromise as Promise<T>

/**
 * 测试 vault 路径与目标文件夹是否可写。
 * 后端用中文 msg 返回不可用原因；这里 suppressToast，由页面就地展示。
 */
export const testKnowledgePath = async (data: {
  vault_path: string
  target_folder: string
}): Promise<PathTestResult> => {
  const res = await read<Partial<PathTestResult>>(
    request.post('/knowledge/config/test', data, { suppressToast: true }),
  )
  return {
    ok: Boolean(res?.ok),
    message: res?.message || (res?.ok ? '路径可用' : '这个路径不可用，请检查后重试'),
  }
}

/** 立刻把一个已生成的笔记导出到 vault（设置页的「预览一次导出」） */
export const exportNoteToVault = async (documentId: string): Promise<ExportRecord> => {
  return await read<ExportRecord>(
    request.post(`/knowledge/export/${encodeURIComponent(documentId)}`, undefined, {
      suppressToast: true,
    }),
  )
}

export const getKnowledgeExports = async (): Promise<ExportRecord[]> => {
  const data = await read<ExportRecord[] | { items?: ExportRecord[]; records?: ExportRecord[] }>(
    request.get('/knowledge/exports', { suppressToast: true }),
  )
  const list = Array.isArray(data) ? data : data?.items || data?.records || []
  return list.map(item => ({
    ...item,
    exported_at: item.exported_at || (item as any).created_at || '',
  }))
}

/** 手动触发一次简报生成（失败重试） */
export const runBriefing = async (): Promise<Briefing | null> => {
  const data = await read<Briefing | null>(
    request.post('/knowledge/briefing/run', undefined, { suppressToast: true }),
  )
  return data ?? null
}

/** 取今日简报；后端返回 data: null 表示今天还没生成 */
export const getBriefing = async (): Promise<Briefing | null> => {
  const data = await read<Briefing | null>(
    request.get('/knowledge/briefing', { suppressToast: true }),
  )
  return data ?? null
}
