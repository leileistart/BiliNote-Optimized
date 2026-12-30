/**
 * 原文时间戳 → 原片跳转链接（纯函数，渲染期转换，不改落库内容）。
 *
 * 后端书面原文里的标记写法并不统一（*Content-[mm:ss]*、Content:[mm:ss] 等），
 * 且原文链路从未经过 note_helper.replace_content_markers，所以这里在前端统一识别。
 * 复制原文 / 导出 .md 使用原始数据，不经过本模块。
 */

/** 独立时间标记：Content:[mm:ss]、Content-[mm:ss]、*Content-mm:ss*，支持 h:mm:ss */
export const ORIGIN_TIMESTAMP_RE = /\*?Content[:\-]\[?(\d{1,2}(?::\d{2}){1,2})\]?\*?/g

/** 不做秒级跳转的平台：没有稳定的时间参数，生成链接只会 404 */
const NO_SEEK_PLATFORMS = new Set(['xiaohongshu', 'xiaoyuzhou', 'local'])
/** 可打开视频页、但无稳定秒级定位参数的平台 */
const PAGE_ONLY_PLATFORMS = new Set(['douyin', 'kuaishou'])

export interface OriginTimestampToken {
  /** 原始标记文本，如 *Content:[01:01]* */
  raw: string
  /** 展示用时间标签，如 01:01 / 01:02:30 */
  label: string
  /** 换算后的秒数 */
  seconds: number
  /** 在原文中的起止位置 */
  start: number
  end: number
  /** 对应原片链接；无稳定跳转时为 null */
  url: string | null
}

const pad2 = (n: number) => String(n).padStart(2, '0')

/** mm:ss / h:mm:ss → 秒数；非法值返回 null */
export const parseTimestampClock = (clock: string): number | null => {
  const parts = clock.split(':').map(Number)
  if (parts.length < 2 || parts.length > 3) return null
  if (parts.some(n => !Number.isInteger(n) || n < 0)) return null
  if (parts.length === 3 && parts[1] > 59) return null
  if (parts[parts.length - 1] > 59) return null
  return parts.reduce((total, n) => total * 60 + n, 0)
}

/** 统一展示格式：mm:ss 或 h:mm:ss */
export const formatTimestampLabel = (clock: string): string => {
  const parts = clock.split(':').map(Number)
  if (parts.length === 3) return `${pad2(parts[0])}:${pad2(parts[1])}:${pad2(parts[2])}`
  return `${pad2(parts[0] || 0)}:${pad2(parts[1] || 0)}`
}

/** 从 videoUrl 反推平台，避免历史数据缺少 platform 字段 */
const inferPlatform = (videoUrl: string): string => {
  if (/bilibili\.com/i.test(videoUrl)) return 'bilibili'
  if (/youtube\.com|youtu\.be/i.test(videoUrl)) return 'youtube'
  if (/douyin\.com/i.test(videoUrl)) return 'douyin'
  if (/kuaishou\.com/i.test(videoUrl)) return 'kuaishou'
  if (/xiaohongshu\.com/i.test(videoUrl)) return 'xiaohongshu'
  if (/xiaoyuzhou\.fm/i.test(videoUrl)) return 'xiaoyuzhou'
  return ''
}

/**
 * 构造跳转 URL：用 URL 对象处理查询参数，自动补 '?' 并保留分 P 参数，
 * 顺带规避后端单 P 场景拼出 `.../BVxxx&t=61`（缺 '?'）的既有缺陷。
 */
export const buildOriginTimestampUrl = (
  videoUrl: string | undefined,
  platform: string | undefined,
  seconds: number,
): string | null => {
  const base = (videoUrl || '').trim()
  if (!base || !/^https?:\/\//i.test(base)) return null
  const resolvedPlatform = (platform || inferPlatform(base)).toLowerCase()
  if (NO_SEEK_PLATFORMS.has(resolvedPlatform)) return null

  let url: URL
  try {
    url = new URL(base)
  } catch {
    return null
  }
  if (PAGE_ONLY_PLATFORMS.has(resolvedPlatform)) return url.toString()

  url.searchParams.set('t', resolvedPlatform === 'youtube' ? `${seconds}s` : String(seconds))
  return url.toString()
}

/** 扫描原文里的全部时间标记，供对照模式逐段渲染 */
export const findOriginTimestamps = (
  markdown: string,
  videoUrl?: string,
  platform?: string,
): OriginTimestampToken[] => {
  const tokens: OriginTimestampToken[] = []
  const re = new RegExp(ORIGIN_TIMESTAMP_RE.source, 'g')
  for (const match of (markdown || '').matchAll(re)) {
    const clock = match[1]
    const seconds = parseTimestampClock(clock)
    if (seconds === null) continue
    tokens.push({
      raw: match[0],
      label: formatTimestampLabel(clock),
      seconds,
      start: match.index ?? 0,
      end: (match.index ?? 0) + match[0].length,
      url: buildOriginTimestampUrl(videoUrl, platform, seconds),
    })
  }
  return tokens
}

/** 把原文时间标记替换为 Markdown 链接，交给现有 note-time-chip 渲染 */
export const linkOriginTimestamps = (
  markdown: string,
  videoUrl?: string,
  platform?: string,
): string => {
  if (!markdown) return ''
  return markdown.replace(ORIGIN_TIMESTAMP_RE, (match, clock: string) => {
    const seconds = parseTimestampClock(clock)
    if (seconds === null) return match
    const url = buildOriginTimestampUrl(videoUrl, platform, seconds)
    if (!url) return match
    return `[原片 @ ${formatTimestampLabel(clock)}](${url})`
  })
}
