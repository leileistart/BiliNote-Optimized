import type { GenerateRequest, NoteType, Platform, PrefetchedMeta } from './types'
import { detectPlatform } from './platform'
import { type XiaohongshuPrefetch, isCompleteXiaohongshuPrefetch, readXiaohongshuPrefetch } from './xiaohongshu-prefetch'
import { type XiaoyuzhouPrefetch, isCompleteXiaoyuzhouPrefetch, readXiaoyuzhouPrefetch } from './xiaoyuzhou-prefetch'

// background 向当前 tab 的 content script 索要页面预取数据
export const PREFETCH_MESSAGE = 'bilinote-prefetch'
export const PREFETCH_TIMEOUT_MS = 1200

export type PagePrefetch = XiaoyuzhouPrefetch | XiaohongshuPrefetch

export function supportsPrefetch(platform: Platform | null | undefined): boolean {
  return platform === 'xiaohongshu' || platform === 'xiaoyuzhou'
}

export function prefetchTarget(tabId: number): string {
  return `content-script@${tabId}`
}

// content script 侧：按当前页面平台读取预取信息
export function collectPagePrefetch(url = window.location.href, doc: Document = document): PagePrefetch | null {
  const platform = detectPlatform(url)
  if (platform === 'xiaoyuzhou')
    return readXiaoyuzhouPrefetch(doc)
  if (platform === 'xiaohongshu')
    return readXiaohongshuPrefetch(doc)
  return null
}

// 消息传回来的数据不可信，按平台重新校验；字段不完整就当没预取
export function normalizePagePrefetch(platform: Platform, raw: unknown): PagePrefetch | null {
  if (platform === 'xiaoyuzhou')
    return isCompleteXiaoyuzhouPrefetch(raw) ? raw : null
  if (platform === 'xiaohongshu')
    return isCompleteXiaohongshuPrefetch(raw) ? raw : null
  return null
}

export function resolveNoteType(platform: Platform, prefetch: PagePrefetch | null): NoteType | null {
  // 小宇宙单集固定是音频：后端 note_type 只接受 null / video / images，
  // 传 'audio' 会被 422；音频形态由后端下载器回传 media_type=audio，这里留空。
  if (platform === 'xiaoyuzhou')
    return null
  if (platform === 'xiaohongshu' && prefetch && 'note_type' in prefetch)
    return prefetch.note_type
  return null
}

// 提交体：note_type 始终透传（可空）；prefetched_meta 仅在字段完整时附带
export function attachPrefetch(payload: GenerateRequest, platform: Platform, raw: unknown): GenerateRequest {
  const prefetch = normalizePagePrefetch(platform, raw)
  const body: GenerateRequest = { ...payload, note_type: resolveNoteType(platform, prefetch) }
  if (!prefetch)
    return body

  let meta: PrefetchedMeta
  if ('audio_url' in prefetch) {
    meta = {
      title: prefetch.title,
      duration: prefetch.duration,
      audio_url: prefetch.audio_url,
      podcast: prefetch.podcast,
    }
  }
  else {
    meta = { desc: prefetch.desc, images: prefetch.images }
  }
  body.prefetched_meta = meta
  return body
}

// 拿不到（content script 未注入 / 超时 / 抛错）就返回 null，静默回落
export async function awaitPagePrefetch(sender: () => Promise<unknown>): Promise<unknown> {
  try {
    return await Promise.race([
      sender(),
      new Promise<null>(resolve => setTimeout(() => resolve(null), PREFETCH_TIMEOUT_MS)),
    ])
  }
  catch (e) {
    console.warn('[bilinote] 页面预取不可用，按原流程提交:', (e as Error).message)
    return null
  }
}
