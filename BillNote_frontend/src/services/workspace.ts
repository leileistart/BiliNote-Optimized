import type { DocumentListQuery, TaskListQuery } from '@/types/workspace'

/**
 * 工作台接口客户端。
 *
 * 后端工作台分支（/api/tasks、/api/documents）尚未合并时，这些接口会返回 404。
 * 这里用原生 fetch 而不是 utils/request 的 axios：
 *  - 需要拿到 HTTP 状态码来区分「接口不存在」和「真的失败」，axios 拦截器把响应体
 *    换成了业务对象，状态码拿不到；
 *  - 避免每个探测请求都触发全局红色 toast。
 */
const API_BASE = ((import.meta.env.VITE_API_BASE_URL as string | undefined) || '/api').replace(/\/$/, '')

export class WorkspaceApiError extends Error {
  status: number

  constructor(message: string, status: number) {
    super(message)
    this.name = 'WorkspaceApiError'
    this.status = status
  }
}

/** 接口不存在：后端工作台分支未合并，前端降级到本地缓存。 */
export const isUnsupportedError = (error: unknown) =>
  error instanceof WorkspaceApiError && (error.status === 404 || error.status === 405)

const buildQuery = (params: Record<string, string | number | boolean | undefined>) => {
  const search = new URLSearchParams()
  Object.entries(params).forEach(([key, value]) => {
    if (value === undefined || value === null || value === '') return
    search.set(key, String(value))
  })
  const query = search.toString()
  return query ? `?${query}` : ''
}

async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), 20000)
  try {
    const response = await fetch(`${API_BASE}${path}`, {
      ...init,
      signal: controller.signal,
      headers: {
        'Content-Type': 'application/json',
        ...(init?.headers || {}),
      },
    })
    const text = await response.text()
    let body: any = null
    try {
      body = text ? JSON.parse(text) : null
    } catch {
      body = text
    }

    if (!response.ok) {
      const message = body?.msg || body?.detail || body?.message || `请求失败（${response.status}）`
      throw new WorkspaceApiError(String(message), response.status)
    }
    if (body && typeof body === 'object' && 'code' in body) {
      if (body.code !== 0) {
        throw new WorkspaceApiError(body.msg || '请求失败', response.status)
      }
      return body.data as T
    }
    return body as T
  } catch (error) {
    if (error instanceof WorkspaceApiError) throw error
    if ((error as Error)?.name === 'AbortError') {
      throw new WorkspaceApiError('请求超时，请稍后重试', 0)
    }
    throw new WorkspaceApiError('网络请求失败，请检查后端是否启动', 0)
  } finally {
    clearTimeout(timer)
  }
}

const taskParams = (query: TaskListQuery) => ({
  page: query.page,
  page_size: query.pageSize,
  keyword: query.keyword,
  platform: query.platform,
  status: query.status,
  start_date: query.startDate,
  end_date: query.endDate,
})

export const workspaceApi = {
  listTasks: (query: TaskListQuery) => api<any>(`/tasks${buildQuery(taskParams(query))}`),

  batchTaskStatus: (taskIds: string[]) =>
    api<any>(`/tasks/batch_status${buildQuery({ task_ids: taskIds.join(',') })}`),

  getTask: (taskId: string) => api<any>(`/tasks/${encodeURIComponent(taskId)}`),

  cancelTask: (taskId: string) =>
    api<any>(`/tasks/${encodeURIComponent(taskId)}/cancel`, { method: 'POST' }),

  retryTask: (taskId: string) =>
    api<any>(`/tasks/${encodeURIComponent(taskId)}/retry`, { method: 'POST' }),

  deleteTask: (taskId: string) =>
    api<any>(`/tasks/${encodeURIComponent(taskId)}`, { method: 'DELETE' }),

  listDocuments: (query: DocumentListQuery, startDate?: string, endDate?: string) =>
    api<any>(
      `/documents${buildQuery({
        page: query.page,
        page_size: query.pageSize,
        keyword: query.keyword,
        platform: query.platform,
        favorite: query.favorite === undefined ? undefined : String(query.favorite),
        note_style_type: query.noteStyleType,
        note_depth: query.noteDepth,
        sort: query.sort,
        start_time: startDate,
        end_time: endDate,
      })}`,
    ),

  getDocument: (documentId: string) => api<any>(`/documents/${encodeURIComponent(documentId)}`),

  updateDocument: (documentId: string, patch: Record<string, any>) =>
    api<any>(`/documents/${encodeURIComponent(documentId)}`, {
      method: 'PATCH',
      body: JSON.stringify(patch),
    }),

  deleteDocument: (documentId: string) =>
    api<any>(`/documents/${encodeURIComponent(documentId)}`, { method: 'DELETE' }),
}
