/**
 * 笔记阅读页的纯函数工具：截图预处理、图片画廊、时间戳解析。
 *
 * 后端生成截图时会把 `*Screenshot-[mm:ss]*` 标记替换成 `![](/static/...)`，
 * 没有保留时间戳。这里从图片前面的「原片 @ mm:ss」链接反推，用于灯箱里的「跳到原片」。
 */

export interface NoteImageItem {
  src: string
  alt: string
  /** 关联的原片时间（秒），没有则为 undefined */
  seconds?: number
  /** 展示用的时间文案，如 04:16 */
  label?: string
  /** 原片带时间参数的链接 */
  originUrl?: string
}

const ORIGIN_LINK_RE = /原片\s*@\s*(\d{1,2}):(\d{2})\]\(([^)\s]+)\)/g
const SCREENSHOT_MARKER_RE = /\*?Screenshot-(?:\[(\d{2}):(\d{2})\]|(\d{2}):(\d{2}))\*?/g
const IMAGE_RE = /!\[([^\]]*)\]\(([^)\s]+)(?:\s+"[^"]*")?\)/g

export const secondsToLabel = (seconds: number): string => {
  const total = Math.max(0, Math.round(seconds))
  const h = Math.floor(total / 3600)
  const m = Math.floor((total % 3600) / 60)
  const s = total % 60
  const mm = String(m).padStart(2, '0')
  const ss = String(s).padStart(2, '0')
  return h > 0 ? `${h}:${mm}:${ss}` : `${mm}:${ss}`
}

export const resolveNoteImageSrc = (src: string, baseUrl: string): string => {
  if (!src) return src
  if (src.startsWith('/')) return `${baseUrl}${src}`
  return src
}

/** 截图全部生成失败时，后端会保留 `*Screenshot-[mm:ss]*` 原文；转成可渲染的占位图。 */
export const prepareNoteMarkdown = (markdown: string): string =>
  (markdown || '')
    .replace(/^>\s*来源链接：[^\n]*\n*/m, '')
    .replace(SCREENSHOT_MARKER_RE, (_match, mm1, ss1, mm2, ss2) => {
      const mm = mm1 || mm2
      const ss = ss1 || ss2
      return `![原片截图 @ ${mm}:${ss}](screenshot-missing:${mm}:${ss})`
    })

const nearestOrigin = (markdown: string, index: number): Pick<NoteImageItem, 'seconds' | 'label' | 'originUrl'> => {
  const before = markdown.slice(Math.max(0, index - 600), index)
  let result: Pick<NoteImageItem, 'seconds' | 'label' | 'originUrl'> = {}
  for (const match of before.matchAll(ORIGIN_LINK_RE)) {
    result = {
      seconds: Number(match[1]) * 60 + Number(match[2]),
      label: `${match[1].padStart(2, '0')}:${match[2]}`,
      originUrl: match[3],
    }
  }
  return result
}

/** 扫描正文图片，供灯箱前后翻页；跳过失败占位。 */
export const buildImageGallery = (markdown: string, baseUrl: string): NoteImageItem[] => {
  const items: NoteImageItem[] = []
  for (const match of (markdown || '').matchAll(IMAGE_RE)) {
    const alt = (match[1] || '').trim()
    const rawSrc = match[2]
    if (!rawSrc || rawSrc.startsWith('screenshot-missing:')) continue
    const origin = nearestOrigin(markdown, match.index ?? 0)
    const altTime = alt.match(/(\d{1,2}):(\d{2})/)
    const fallback =
      altTime && !origin.seconds
        ? {
            seconds: Number(altTime[1]) * 60 + Number(altTime[2]),
            label: `${altTime[1].padStart(2, '0')}:${altTime[2]}`,
          }
        : {}
    items.push({
      src: resolveNoteImageSrc(rawSrc, baseUrl),
      alt: alt || '笔记截图',
      ...fallback,
      ...origin,
    })
  }
  return items
}

/** 从占位图地址里取出时间，如 screenshot-missing:04:16 */
export const parseMissingTimestamp = (src: string): { seconds: number; label: string } | null => {
  const match = /^screenshot-missing:(\d{1,2}):(\d{2})$/.exec(src)
  if (!match) return null
  return {
    seconds: Number(match[1]) * 60 + Number(match[2]),
    label: `${match[1].padStart(2, '0')}:${match[2]}`,
  }
}
