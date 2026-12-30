import request from '@/utils/request.ts'

export interface DownloaderCookie {
  platform?: string
  cookie: string
}

/** 仅返回配置状态，不含任何 Cookie 明文 */
export interface DownloaderCookieMeta {
  platform: string
  configured: boolean
  entry_count: number
  required_fields: string[]
  missing_required: string[]
  updated_at: string | null
}

/** DEPRECATED：会回传明文 Cookie，仅保留给旧调用方；新界面一律用元数据接口 */
export const getDownloaderCookie = async (id?: string): Promise<DownloaderCookie | null> => {
  // 拦截器已把 axios 响应解包成 data，这里补一个类型断言
  return (await request.get(`/get_downloader_cookie/${id}`)) as unknown as DownloaderCookie | null
}

/** 读取某平台 Cookie 的配置状态元数据 */
export const getDownloaderCookieMeta = async (id: string): Promise<DownloaderCookieMeta> => {
  return (await request.get(`/downloader_cookie_meta/${encodeURIComponent(id)}`)) as unknown as DownloaderCookieMeta
}

export const updateDownloaderCookie = async (data: { cookie: string; platform: any }) => {
  return await request.post('/update_downloader_cookie', data)
}
