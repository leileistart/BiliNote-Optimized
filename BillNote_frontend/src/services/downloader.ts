import request from '@/utils/request.ts'

export interface DownloaderCookie {
  platform?: string
  cookie: string
}

/** 读取某平台已保存的 Cookie；未配置时后端 data 为 null */
export const getDownloaderCookie = async (id?: string): Promise<DownloaderCookie | null> => {
  // 拦截器已把 axios 响应解包成 data，这里补一个类型断言
  return (await request.get(`/get_downloader_cookie/${id}`)) as unknown as DownloaderCookie | null
}

export const updateDownloaderCookie = async (data: { cookie: string; platform: any }) => {
  return await request.post('/update_downloader_cookie', data)
}
