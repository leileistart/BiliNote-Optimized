import request from '@/utils/request'

/** FR-34：批量队列。后端 /api/batches。 */

export interface BatchEntry {
  task_id: string
  seq: number
  title: string | null
  video_url: string | null
  platform: string | null
  status: string
  error_message: string | null
  created_at: string | null
  finished_at: string | null
}

export interface BatchItem {
  id: number
  name: string
  source: string
  source_url: string | null
  status: 'pending' | 'running' | 'paused' | 'done' | 'cancelled'
  total: number
  done: number
  failed: number
  skipped: number
  active?: number
  collection_id: number | null
  concurrency: number
  created_at: string | null
  updated_at: string | null
  finished_at: string | null
  entries?: BatchEntry[]
}

export interface BatchPreviewResult {
  items: Array<{ video_url: string; platform: string; video_id: string }>
  unsupported: Array<{ line: string; reason: string }>
  duplicates: number
  total_lines: number
  processable: number
}

const unwrap = (resp: any) => {
  const body = resp?.data ?? resp
  if (body && typeof body === 'object' && 'code' in body) {
    if (body.code !== 0) throw Object.assign(new Error(body.msg || '请求失败'), { msg: body.msg })
    return body.data
  }
  return body
}

export const previewBatch = async (text: string): Promise<BatchPreviewResult> => {
  return unwrap(await request.post('/batches/preview', { text }, { suppressToast: true }))
}

export const createBatch = async (payload: {
  name?: string
  items: Array<{ video_url: string; platform?: string; title?: string }>
  concurrency?: number
  interval_min_ms?: number
  interval_max_ms?: number
  skip_existing?: boolean
}): Promise<BatchItem> => {
  return unwrap(await request.post('/batches', payload, { suppressToast: true }))
}

export const listBatches = async (): Promise<BatchItem[]> => {
  const data = await unwrap(await request.get('/batches', { suppressToast: true }))
  return data?.items || []
}

export const getBatch = async (id: number): Promise<BatchItem> => {
  return unwrap(await request.get(`/batches/${id}`, { suppressToast: true }))
}

export const pauseBatch = async (id: number) => unwrap(await request.post(`/batches/${id}/pause`, {}, { suppressToast: true }))
export const resumeBatch = async (id: number) => unwrap(await request.post(`/batches/${id}/resume`, {}, { suppressToast: true }))
export const cancelBatch = async (id: number) => unwrap(await request.post(`/batches/${id}/cancel`, {}, { suppressToast: true }))
export const retryBatchFailed = async (id: number) => unwrap(await request.post(`/batches/${id}/retry_failed`, {}, { suppressToast: true }))
export const deleteBatch = async (id: number) => unwrap(await request.delete(`/batches/${id}`, { suppressToast: true }))
