import request from '@/utils/request'

/** FR-21：生成预设 = 一次生成的全部可调参数的命名快照（不含笔记类型）。 */
export interface Preset {
  id: number
  name: string
  builtin: boolean
  description?: string
  model_name?: string | null
  provider_id?: string | null
  note_depth?: 'brief' | 'standard'
  format?: string[]
  extras?: string
  transcriber_type?: string | null
  whisper_model_size?: string | null
  whisper_device?: string | null
  language?: string | null
  default_collection_id?: number | null
  created_at?: string
  updated_at?: string
}

export interface PresetRecommend {
  preset_id: number | null
  preset_name: string | null
  reason: string
}

export interface ExtrasCheckResult {
  level: 'ok' | 'warn' | 'block'
  normalized: string
  violations: Array<{ id: string; hint: string }>
  conflicts: Array<{ id: string; switch: string; label: string; current: boolean; expect: boolean }>
  warnings: Array<{ id: string; hint: string }>
}

const unwrap = (resp: any) => {
  const body = resp?.data ?? resp
  if (body && typeof body === 'object' && 'code' in body) {
    if (body.code !== 0) throw Object.assign(new Error(body.msg || '请求失败'), { msg: body.msg, code: body.code })
    return body.data
  }
  return body
}

export const listPresets = async (): Promise<Preset[]> => {
  const data = await unwrap(await request.get('/presets', { suppressToast: true }))
  return data?.items || []
}

export const createPreset = async (payload: Partial<Preset>): Promise<Preset> => {
  return unwrap(await request.post('/presets', payload, { suppressToast: true }))
}

export const updatePreset = async (id: number, payload: Partial<Preset>): Promise<Preset> => {
  return unwrap(await request.patch(`/presets/${id}`, payload, { suppressToast: true }))
}

export const deletePreset = async (id: number): Promise<void> => {
  await unwrap(await request.delete(`/presets/${id}`, { suppressToast: true }))
}

export const importPresets = async (presets: Partial<Preset>[]) => {
  return unwrap(await request.post('/presets/import', { presets }, { suppressToast: true }))
}

export const exportPresets = async () => {
  return unwrap(await request.get('/presets/export', { suppressToast: true }))
}

export const recommendPreset = async (params: {
  platform?: string
  duration?: number
  title?: string
  last_used?: number
}): Promise<PresetRecommend> => {
  return unwrap(await request.get('/presets/recommend', { params, suppressToast: true }))
}

export const checkExtras = async (extras: string, format: string[], noteDepth?: string): Promise<ExtrasCheckResult> => {
  return unwrap(
    await request.post('/extras/check', { extras, format, note_depth: noteDepth || 'standard' }, { suppressToast: true }),
  )
}
