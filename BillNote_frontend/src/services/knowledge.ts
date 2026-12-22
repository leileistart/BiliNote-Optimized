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
  daily_brief_time: string
  /** 每周回顾的星期：0=周一 …… 6=周日 */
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
  daily_brief_time: '21:30',
  weekly_review_day: 6,
  weekly_review_time: '20:00',
}

export type ExportStatus = 'success' | 'conflict' | 'failed'

/** 一条导出记录：对应 GET /api/knowledge/exports 的元素 */
export interface ExportRecord {
  id: string
  document_id: string
  /** 写入 vault 的完整文件路径 */
  file_path: string
  /** 书面原文那份文件的路径（原文不可用时为空） */
  verbatim_file_path?: string
  status: ExportStatus
  /** 失败原因（仅 status=failed 时有值） */
  error?: string | null
  /** 导出时间，ISO 字符串 */
  exported_at: string
}

/**
 * 今日简报：对应 GET /api/knowledge/briefing。
 * 后端不返回 status，前端用 exists + records 里最近一条的 status 推导展示状态。
 */
export interface Briefing {
  /** 简报类型，如 daily / weekly */
  type?: string | null
  /** 简报对应日期，YYYY-MM-DD */
  date: string
  /** 周次信息，后端原样返回 */
  week?: string | number | null
  /** 简报所属文档 ID */
  document_id?: string | null
  /** 写入 vault 的文件路径 */
  path?: string | null
  /** 今天是否已经生成了简报文件 */
  exists: boolean
  /** Markdown 正文 */
  content?: string | null
  /** 当天与该简报相关的导出记录，用于判断最近一次是否失败 */
  records?: ExportRecord[] | null
  /** 后端可直接给出 obsidian:// 打开链接；缺省时前端用 path 拼 */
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

/** 简报类型：与后端 /api/knowledge/briefing 的 type 参数一致 */
export type BriefingType = 'daily' | 'weekly'

/** 手动触发一次简报生成（失败重试）；type 必填，daily=日报 / weekly=周报 */
export const runBriefing = async (type: BriefingType = 'daily'): Promise<Briefing | null> => {
  const data = await read<Briefing | null>(
    request.post('/knowledge/briefing/run', undefined, {
      params: { type },
      suppressToast: true,
    }),
  )
  return data ?? null
}

/** 取简报；后端返回 data: null 表示还没生成。type 必填，否则后端会直接报参数错误 */
export const getBriefing = async (type: BriefingType = 'daily'): Promise<Briefing | null> => {
  const data = await read<Briefing | null>(
    request.get('/knowledge/briefing', { params: { type }, suppressToast: true }),
  )
  return data ?? null
}
