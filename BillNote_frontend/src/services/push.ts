import request from '@/utils/request'

/** FR-30：三方推送（飞书 / Notion / Flomo）。后端 /api/push。 */

export type PushTargetType = 'feishu' | 'feishu_bot' | 'notion' | 'flomo'

export interface PushTarget {
  id: number
  type: PushTargetType
  name: string
  config: Record<string, any>
  enabled: boolean
  /** secret 永不回显：只有「已配置」布尔与各字段前 4 位摘要（{field}_hint） */
  secret_configured: boolean
  last_check_at: string | null
  last_error: string | null
  created_at?: string
  updated_at?: string
  [key: string]: any
}

export interface PushRecordItem {
  id: number
  document_id: string
  target_id: number
  external_id: string | null
  external_url: string | null
  status: 'ok' | 'failed'
  error: string | null
  created_at: string | null
}

export interface PushFailure {
  stage: 'auth' | 'config' | 'network' | 'api'
  human_msg?: string
  [key: string]: any
}

const unwrap = (resp: any) => {
  const body = resp?.data ?? resp
  if (body && typeof body === 'object' && 'code' in body) {
    if (body.code !== 0) {
      const err = Object.assign(new Error(body.msg || '请求失败'), {
        msg: body.msg,
        failure: body.data as PushFailure | null,
      })
      throw err
    }
    return body.data
  }
  return body
}

export const listTargets = async (): Promise<PushTarget[]> => {
  const data = await unwrap(await request.get('/push/targets', { suppressToast: true }))
  return data?.items || []
}

export const createTarget = async (
  type: PushTargetType,
  name: string,
  config: Record<string, any>,
  secret: Record<string, any>,
): Promise<PushTarget> => {
  return unwrap(await request.post('/push/targets', { type, name, config, secret }, { suppressToast: true }))
}

/** secret 留空 = 不改凭据 */
export const updateTarget = async (
  id: number,
  payload: { name?: string; config?: Record<string, any>; secret?: Record<string, any>; enabled?: boolean },
): Promise<PushTarget> => {
  return unwrap(await request.patch(`/push/targets/${id}`, payload, { suppressToast: true }))
}

export const deleteTarget = async (id: number): Promise<void> => {
  await unwrap(await request.delete(`/push/targets/${id}`, { suppressToast: true }))
}

/** 推一条测试内容，失败抛错（err.failure.stage 可定位环节） */
export const testTarget = async (id: number): Promise<Record<string, any>> => {
  return unwrap(await request.post(`/push/targets/${id}/test`, {}, { suppressToast: true }))
}

export const pushDocument = async (
  documentId: string,
  targetId: number,
): Promise<{
  external_id?: string
  external_url?: string
  target_type?: string
  in_folder?: boolean | null
  warning?: string
}> => {
  return unwrap(
    await request.post(`/push/documents/${documentId}`, { target_id: targetId }, { suppressToast: true }),
  )
}

export const listPushRecords = async (documentId?: string): Promise<PushRecordItem[]> => {
  const query = documentId ? `?document_id=${encodeURIComponent(documentId)}` : ''
  const data = await unwrap(await request.get(`/push/records${query}`, { suppressToast: true }))
  return data?.items || []
}
