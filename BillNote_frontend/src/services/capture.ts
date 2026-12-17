import request from '@/utils/request'

/** 投递令牌状态：永远不含明文与哈希 */
export interface CaptureTokenState {
  exists: boolean
  token_hint?: string
  created_at?: string | null
  expires_at?: string | null
  last_used_at?: string | null
  expired?: boolean
}

/** 生成 / 轮换令牌的返回：明文只在这里出现一次 */
export interface CaptureTokenCreated extends CaptureTokenState {
  token: string
  token_hint: string
  created_at: string
  expires_at: string | null
}

export interface CaptureAddress {
  ip: string
  url: string
  /** 本机 TCP 探测结果：false 通常意味着服务只监听 127.0.0.1 */
  reachable: boolean
  preferred: boolean
}

export interface CaptureServerInfo {
  host: string
  port: number
  page_path: string
  loopback_only: boolean
  addresses: CaptureAddress[]
  primary_url: string | null
  hint: string
}

export interface CaptureRecentItem {
  task_id: string
  title: string
  video_url: string
  platform: string
  platform_label: string
  status: string
  status_label: string
  stage: string
  progress: number
  created_at: string | null
}

export interface CaptureOption {
  value: string
  label: string
}

export interface CaptureInfo {
  enabled: boolean
  token: CaptureTokenState
  server: CaptureServerInfo
  note_style_types: CaptureOption[]
  note_depths: CaptureOption[]
  platforms: Record<string, string>
  recent: CaptureRecentItem[]
  lan_only: boolean
}

/** 设置页 / 投递页的运行信息（开关、局域网地址、选项、最近记录） */
export const getCaptureInfo = async (refresh = false): Promise<CaptureInfo> => {
  return await request.get('/capture/info', { params: refresh ? { refresh: true } : undefined })
}

/** 生成新令牌（会立即作废旧令牌） */
export const generateCaptureToken = async (): Promise<CaptureTokenCreated> => {
  return await request.post('/capture/token')
}

export const revokeCaptureToken = async (): Promise<{ revoked: boolean }> => {
  return await request.delete('/capture/token')
}

/** 手机投递总开关 */
export const setCaptureEnabled = async (enabled: boolean): Promise<{ enabled: boolean }> => {
  return await request.put('/capture/settings', { enabled })
}

export const getCaptureRecent = async (limit = 8): Promise<{ items: CaptureRecentItem[] }> => {
  return await request.get('/capture/recent', { params: { limit } })
}
