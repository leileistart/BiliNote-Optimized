import request from '@/utils/request'

/** FR-35：收藏夹 / 播放列表整批。后端 /api/playlist。 */

export interface PlaylistItem {
  video_id: string
  title: string
  duration: number
  cover: string
  owner: string
  url: string
  invalid: boolean
  invalid_reason: string
  /** 已生成过笔记的文档 id（无则为空） */
  existing_document_id?: string | null
}

export interface PlaylistResolveResult {
  platform: 'bilibili' | 'youtube'
  title: string
  owner: string
  total: number
  items: PlaylistItem[]
  has_more: boolean
}

export type PlaylistMode = 'full' | 'verbatim_only' | 'skip'

const unwrap = (resp: any) => {
  const body = resp?.data ?? resp
  if (body && typeof body === 'object' && 'code' in body) {
    if (body.code !== 0) {
      throw Object.assign(new Error(body.msg || '请求失败'), {
        msg: body.msg,
        failure: body.data as Record<string, any> | null,
      })
    }
    return body.data
  }
  return body
}

export const resolvePlaylist = async (
  url: string,
  limit: number = 100,
): Promise<PlaylistResolveResult> => {
  return unwrap(await request.post('/playlist/resolve', { url, limit }, { suppressToast: true }))
}

export const submitPlaylist = async (payload: {
  platform: string
  source_url: string
  title?: string
  items: Array<{ video_id: string; title?: string; duration?: number; mode: PlaylistMode }>
  collection_id?: number
  collection_name?: string
  skip_existing?: boolean
  concurrency?: number
}): Promise<any> => {
  return unwrap(await request.post('/playlist/submit', payload, { suppressToast: true }))
}
