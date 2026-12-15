// 小红书笔记页把笔记数据挂在 window.__INITIAL_STATE__，内联在 <script> 里。
// 内容脚本（隔离世界）读不到页面 window 变量，所以直接取脚本源码再解析 JSON。
// 纯可选增强：任何一步失败都返回 null，静默回落到后端自己解析页面。

// 与后端 note_type / media_type 契约一致：图文形态是 'images'（复数）
export type XiaohongshuNoteType = 'video' | 'images'

export interface XiaohongshuPrefetch {
  note_type: XiaohongshuNoteType
  desc: string
  images: string[]
}

type AnyRecord = Record<string, any>

const STATE_MARK = '__INITIAL_STATE__'

function asRecord(value: unknown): AnyRecord | null {
  return value && typeof value === 'object' && !Array.isArray(value) ? value as AnyRecord : null
}

function pickString(value: unknown): string {
  return typeof value === 'string' ? value.trim() : ''
}

function normalizeImageUrl(url: string): string {
  if (url.startsWith('//'))
    return `https:${url}`
  return url
}

function findNote(root: AnyRecord | null): AnyRecord | null {
  const detailMap = asRecord(asRecord(root?.note)?.noteDetailMap)
  if (detailMap) {
    for (const entry of Object.values(detailMap)) {
      const note = asRecord(asRecord(entry)?.note) ?? asRecord(entry)
      if (note)
        return note
    }
  }
  // 旧版页面：noteData.data.noteData / noteData.noteData
  const noteData = asRecord(root?.noteData)
  return asRecord(asRecord(noteData?.data)?.noteData)
    ?? asRecord(noteData?.noteData)
    ?? asRecord(noteData?.data)
    ?? asRecord(asRecord(root?.note)?.noteData)
}

function pickNoteType(note: AnyRecord): XiaohongshuNoteType | null {
  const type = (pickString(note.type) || pickString(note.noteType)).toLowerCase()
  if (type === 'video')
    return 'video'
  // 页面自身用 normal/image/pic 表示图文，统一映射成后端契约的 'images'
  if (type === 'normal' || type === 'image' || type === 'images' || type === 'pic')
    return 'images'
  // 没写 type 但带视频信息时按视频处理
  if (asRecord(note.video))
    return 'video'
  if (Array.isArray(note.imageList))
    return 'images'
  return null
}

function pickImages(note: AnyRecord): string[] {
  const urls: string[] = []
  const push = (value: unknown) => {
    const url = pickString(value)
    if (url && !urls.includes(url))
      urls.push(normalizeImageUrl(url))
  }

  const list = Array.isArray(note.imageList) ? note.imageList : []
  for (const item of list) {
    const image = asRecord(item)
    if (!image)
      continue
    push(image.urlDefault || image.url || image.urlPre)
    const infoList = Array.isArray(image.infoList) ? image.infoList : []
    for (const info of infoList)
      push(asRecord(info)?.url)
  }
  if (!urls.length)
    push(asRecord(asRecord(note.video)?.image)?.thumbnail)
  return urls
}

export function parseXiaohongshuInitialState(raw: unknown): XiaohongshuPrefetch | null {
  const note = findNote(asRecord(raw))
  if (!note)
    return null

  const noteType = pickNoteType(note)
  if (!noteType)
    return null

  const result: XiaohongshuPrefetch = {
    note_type: noteType,
    desc: pickString(note.desc) || pickString(note.title),
    images: pickImages(note),
  }
  return isCompleteXiaohongshuPrefetch(result) ? result : null
}

export function isCompleteXiaohongshuPrefetch(value: unknown): value is XiaohongshuPrefetch {
  const v = asRecord(value)
  if (!v)
    return false
  return (v.note_type === 'video' || v.note_type === 'images')
    && Array.isArray(v.images)
    && v.images.length > 0
}

function parseStateScript(text: string): unknown {
  const start = text.indexOf('{', text.indexOf(STATE_MARK))
  if (start < 0)
    return null
  const body = text.slice(start, text.lastIndexOf('}') + 1)
  try {
    return JSON.parse(body)
  }
  catch {
    // 页面状态的序列化结果里偶尔带 undefined，换掉后再试一次
    try {
      return JSON.parse(body.replace(/\bundefined\b/g, 'null'))
    }
    catch {
      return null
    }
  }
}

export function readXiaohongshuPrefetch(doc: Document = document): XiaohongshuPrefetch | null {
  try {
    for (const script of Array.from(doc.querySelectorAll('script'))) {
      const text = script.textContent || ''
      if (!text.includes(STATE_MARK))
        continue
      const prefetch = parseXiaohongshuInitialState(parseStateScript(text))
      if (prefetch)
        return prefetch
    }
    return null
  }
  catch (e) {
    console.warn('[bilinote] 小红书预取失败，回落到后端解析:', (e as Error).message)
    return null
  }
}
