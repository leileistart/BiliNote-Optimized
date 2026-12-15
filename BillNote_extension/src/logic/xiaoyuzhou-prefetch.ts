// 小宇宙单集页（Next.js SSR）把单集数据塞在 <script id="__NEXT_DATA__"> 里。
// 在页面内先读出来随提交带给后端，后端命中后就不必再请求页面。
// 读取失败一律返回 null，静默回落到原有流程。

export interface XiaoyuzhouPrefetch {
  title: string
  duration: number
  audio_url: string
  podcast: string
}

const NEXT_DATA_ID = '__NEXT_DATA__'

type AnyRecord = Record<string, any>

function asRecord(value: unknown): AnyRecord | null {
  return value && typeof value === 'object' && !Array.isArray(value) ? value as AnyRecord : null
}

function pickString(value: unknown): string {
  return typeof value === 'string' ? value.trim() : ''
}

function pickNumber(value: unknown): number {
  if (typeof value === 'number' && Number.isFinite(value))
    return value
  if (typeof value === 'string' && value.trim()) {
    const n = Number(value)
    if (Number.isFinite(n))
      return n
  }
  return 0
}

function findEpisode(root: AnyRecord | null): AnyRecord | null {
  const pageProps = asRecord(asRecord(root?.props)?.pageProps)
  if (!pageProps)
    return null
  return asRecord(pageProps.episode)
    ?? asRecord(pageProps.episodeDetail)
    ?? asRecord(asRecord(pageProps.data)?.episode)
    ?? asRecord(pageProps)
}

function findAudioUrl(episode: AnyRecord): string {
  const enclosure = asRecord(episode.enclosure) ?? asRecord(episode.audio) ?? asRecord(episode.media)
  return pickString(enclosure?.url)
    || pickString(episode.audioUrl)
    || pickString(episode.audio_url)
}

function findPodcastName(episode: AnyRecord): string {
  const podcast = asRecord(episode.podcast)
  return pickString(podcast?.title) || pickString(podcast?.name)
}

// 四个字段齐全才算预取成功；缺一个就交给后端走原流程
export function parseXiaoyuzhouNextData(raw: unknown): XiaoyuzhouPrefetch | null {
  const episode = findEpisode(asRecord(raw))
  if (!episode)
    return null

  const result: XiaoyuzhouPrefetch = {
    title: pickString(episode.title),
    duration: pickNumber(episode.duration),
    audio_url: findAudioUrl(episode),
    podcast: findPodcastName(episode),
  }
  return isCompleteXiaoyuzhouPrefetch(result) ? result : null
}

export function isCompleteXiaoyuzhouPrefetch(value: unknown): value is XiaoyuzhouPrefetch {
  const v = asRecord(value)
  if (!v)
    return false
  return Boolean(
    pickString(v.title)
    && pickNumber(v.duration) > 0
    && /^https?:\/\//i.test(pickString(v.audio_url))
    && pickString(v.podcast),
  )
}

export function readXiaoyuzhouPrefetch(doc: Document = document): XiaoyuzhouPrefetch | null {
  try {
    const el = doc.getElementById(NEXT_DATA_ID)
    const text = el?.textContent
    if (!text)
      return null
    return parseXiaoyuzhouNextData(JSON.parse(text))
  }
  catch (e) {
    console.warn('[bilinote] 小宇宙预取失败，回落到后端解析:', (e as Error).message)
    return null
  }
}
