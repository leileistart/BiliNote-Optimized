/* -------------------- 常量 -------------------- */
import {
  BiliBiliLogo,
  DouyinLogo,
  KuaishouLogo,
  LocalLogo,
  XiaohongshuLogo,
  XiaoyuzhouLogo,
  YoutubeLogo,
} from '@/components/Icons/platform.tsx'

export const noteFormats = [
  { label: '目录', value: 'toc' },
  { label: '原片跳转', value: 'link' },
  { label: '原片截图', value: 'screenshot' },
  { label: 'AI总结', value: 'summary' },
] as const

export const noteStyles = [
  { label: '精简', value: 'minimal' },
  { label: '详细', value: 'detailed' },
  { label: '教程', value: 'tutorial' },
  { label: '学术', value: 'academic' },
  { label: '小红书', value: 'xiaohongshu' },
  { label: '生活向', value: 'life_journal' },
  { label: '任务导向', value: 'task_oriented' },
  { label: '商业风格', value: 'business' },
  { label: '会议纪要', value: 'meeting_minutes' },
] as const

/** 内容形态：决定可用的笔记选项与阶段文案（后端用 media_type 回传，规范值为 video / images / audio） */
export type MediaType = 'video' | 'images' | 'audio'

/** 提交给后端的 note_type 取值（小红书不确定内容形态时允许为 null） */
export type NoteType = 'video' | 'audio' | 'images'

export const mediaTypeLabels: Record<MediaType, string> = {
  video: '视频',
  images: '图文',
  audio: '音频',
}

/**
 * 兼容读入旧的 image_text，统一成规范值 images。
 * 对外展示、持久化、mock 与验收都只使用 video / images / audio。
 */
export const normalizeMediaType = (value?: string | null): MediaType | undefined => {
  if (!value) return undefined
  const normalized = String(value).toLowerCase()
  if (normalized === 'image_text' || normalized === 'image') return 'images'
  if (normalized === 'video' || normalized === 'images' || normalized === 'audio') {
    return normalized as MediaType
  }
  return undefined
}

/**
 * 平台清单。顺序即首页下拉顺序（7 项）。
 * - mediaType：该平台主要产出的内容形态，用于前端表单联动与阶段文案
 * - cookie：是否需要在「设置 → 下载配置」填写 Cookie（小宇宙公开 RSS，无需 Cookie）
 */
export const videoPlatforms = [
  { label: '哔哩哔哩', value: 'bilibili', logo: BiliBiliLogo, mediaType: 'video', cookie: true },
  { label: 'YouTube', value: 'youtube', logo: YoutubeLogo, mediaType: 'video', cookie: true },
  { label: '抖音', value: 'douyin', logo: DouyinLogo, mediaType: 'video', cookie: true },
  { label: '快手', value: 'kuaishou', logo: KuaishouLogo, mediaType: 'video', cookie: true },
  { label: '小红书', value: 'xiaohongshu', logo: XiaohongshuLogo, mediaType: 'images', cookie: true },
  { label: '小宇宙', value: 'xiaoyuzhou', logo: XiaoyuzhouLogo, mediaType: 'audio', cookie: false },
  { label: '本地视频', value: 'local', logo: LocalLogo, mediaType: 'video', cookie: false },
] as const

export const platformInfo = (value?: string) => videoPlatforms.find(p => p.value === value)

/** 平台 → 内容形态（未知平台按视频处理，与后端默认值保持一致） */
export const platformMediaType = (value?: string): MediaType =>
  (platformInfo(value)?.mediaType as MediaType | undefined) ?? 'video'

/**
 * 平台 → 提交给后端的 note_type（后端只接受 null / video / images）。
 * - 小红书：前端无法从链接区分视频 / 图文，必须留空（null）交给后端识别；
 *   只有明确从图文入口进入时才传 'images'（当前首页没有该入口，故默认 null）
 * - 小宇宙：留空（null）。纯音频由平台决定，后端下载器会回传 media_type=audio；
 *   传 'audio' 会被后端 note_type 校验拒绝（422）
 * - B 站 / YouTube / 抖音 / 快手 / 本地视频：'video'
 */
export const platformNoteType = (
  value?: string,
  options?: { fromImageTextEntry?: boolean },
): NoteType | null => {
  if (value === 'xiaohongshu') return options?.fromImageTextEntry ? 'images' : null
  if (value === 'xiaoyuzhou') return null
  return 'video'
}

/** 内容形态 → 中文标签（视频 / 图文 / 音频），未知返回空串 */
export const mediaTypeLabel = (value?: string): string => {
  const normalized = normalizeMediaType(value)
  return normalized ? mediaTypeLabels[normalized] : ''
}
