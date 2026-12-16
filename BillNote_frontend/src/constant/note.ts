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

/* -------------------- 笔记类型 / 深度（P1） -------------------- */

export const NOTE_STYLE_TYPE_VALUES = [
  'general',
  'article',
  'decision',
  'tutorial',
  'academic',
  'minutes',
  'journal',
] as const
export type NoteStyleType = (typeof NOTE_STYLE_TYPE_VALUES)[number]

export const NOTE_DEPTH_VALUES = ['brief', 'standard', 'deep'] as const
export type NoteDepth = (typeof NOTE_DEPTH_VALUES)[number]

export const noteStyleTypes: {
  value: NoteStyleType
  label: string
  desc: string
  primary: boolean
}[] = [
  { value: 'general', label: '通用笔记', desc: '导语 + 30 秒看懂 + 章节详解', primary: true },
  { value: 'article', label: '干货文章', desc: '观点标题 + 道法术 + 金句', primary: true },
  { value: 'decision', label: '决策简报', desc: '结论 + 事实 + 行动建议', primary: true },
  { value: 'tutorial', label: '教程指南', desc: '目标 + 步骤 + 坑 + 验证', primary: true },
  { value: 'academic', label: '学术笔记', desc: '问题 + 方法 + 证据 + 局限', primary: false },
  { value: 'minutes', label: '会议纪要', desc: '议题 + 结论 + 待办 + 分歧', primary: false },
  { value: 'journal', label: '生活记录', desc: '时间线 + 片段 + 感受 + 金句', primary: false },
]

export const primaryNoteStyleTypes = noteStyleTypes.filter(item => item.primary)
export const moreNoteStyleTypes = noteStyleTypes.filter(item => !item.primary)

export const noteDepths: { value: NoteDepth; label: string; range: string }[] = [
  { value: 'brief', label: '精简', range: '300~600 字' },
  { value: 'standard', label: '标准', range: '800~1800 字' },
  { value: 'deep', label: '详细', range: '2000~4000 字' },
]

/** 教程默认详细，其余默认标准 */
export const defaultDepthFor = (type?: string | null): NoteDepth =>
  type === 'tutorial' ? 'deep' : 'standard'

/** 旧 9 个 style → 类型 / 深度（用于历史任务回显与旧客户端兼容） */
export const legacyStyleToNoteStyle: Record<
  string,
  { noteStyleType: NoteStyleType; noteDepth: NoteDepth }
> = {
  minimal: { noteStyleType: 'general', noteDepth: 'brief' },
  detailed: { noteStyleType: 'general', noteDepth: 'deep' },
  tutorial: { noteStyleType: 'tutorial', noteDepth: 'deep' },
  academic: { noteStyleType: 'academic', noteDepth: 'standard' },
  xiaohongshu: { noteStyleType: 'article', noteDepth: 'brief' },
  life_journal: { noteStyleType: 'journal', noteDepth: 'standard' },
  task_oriented: { noteStyleType: 'decision', noteDepth: 'brief' },
  business: { noteStyleType: 'decision', noteDepth: 'standard' },
  meeting_minutes: { noteStyleType: 'minutes', noteDepth: 'standard' },
}

export const noteStyleTypeLabel = (value?: string | null): string =>
  noteStyleTypes.find(item => item.value === value)?.label || ''

export const noteDepthLabel = (value?: string | null): string =>
  noteDepths.find(item => item.value === value)?.label || ''

export const noteDepthRange = (value?: string | null): string =>
  noteDepths.find(item => item.value === value)?.range || ''

export interface NoteStyleMeta {
  noteStyleType: NoteStyleType
  noteDepth: NoteDepth
  /** 是否存在可展示的显式元数据（含旧 style 折算） */
  explicit: boolean
  legacyStyle?: string
}

/**
 * 兼容新旧字段：优先 note_style_type / note_depth，缺失时按旧 style 折算。
 * 两者都没有时回退 general/standard，但 explicit=false，避免历史页无中生有。
 */
export const resolveNoteStyleMeta = (raw: {
  note_style_type?: string | null
  noteStyleType?: string | null
  note_depth?: string | null
  noteDepth?: string | null
  style?: string | null
}): NoteStyleMeta => {
  const explicitType = (raw.note_style_type || raw.noteStyleType || '').trim().toLowerCase()
  const explicitDepth = (raw.note_depth || raw.noteDepth || '').trim().toLowerCase()
  const legacyStyle = (raw.style || '').trim().toLowerCase()
  const legacy = legacyStyle ? legacyStyleToNoteStyle[legacyStyle] : undefined

  const type = (
    NOTE_STYLE_TYPE_VALUES.includes(explicitType as NoteStyleType)
      ? explicitType
      : legacy?.noteStyleType || 'general'
  ) as NoteStyleType
  const depth = (
    NOTE_DEPTH_VALUES.includes(explicitDepth as NoteDepth)
      ? explicitDepth
      : legacy?.noteDepth || defaultDepthFor(type)
  ) as NoteDepth

  return {
    noteStyleType: type,
    noteDepth: depth,
    explicit: Boolean(explicitType || explicitDepth || legacyStyle),
    legacyStyle: legacyStyle || undefined,
  }
}

/* -------------------- 类型自动推荐（只推荐类型，不推荐深度） -------------------- */

const RECOMMEND_KEYWORDS: Record<NoteStyleType, string[]> = {
  general: ['分享', '聊聊', '杂谈', '随笔', '复盘', '经验', '总结', 'vlog', '日常记录'],
  article: ['干货', '攻略', '方法', '技巧', '清单', '必看', '收藏', '解析', '认知', '思维', '指南', '秘籍'],
  decision: ['决策', '选择', '对比', '评测', '测评', '值不值', '优缺点', '建议', '方案', '要不要', '哪个好', 'vs'],
  tutorial: ['教程', '手把手', '入门', '实操', '步骤', '安装', '配置', '搭建', '实战', '保姆级', '从零', 'how to', 'tutorial'],
  academic: ['论文', '研究', '实验', '学术', '理论', '模型', '算法', '数据', '实证', 'paper', 'research'],
  minutes: ['会议', '纪要', '议程', '讨论', '汇报', '周会', '例会', '决议', '待办', '复盘会'],
  journal: ['生活', '记录', '旅行', '美食', '情感', '心情', '日记', '周末', '探店', 'vlog'],
}

export interface NoteStyleRecommendation {
  type: NoteStyleType
  score: number
  lead: number
}

/** 标题/正文关键词打分：最高分 ≥ 0.60 且领先第二名 ≥ 0.15 才推荐。 */
export const recommendNoteStyle = (text?: string | null): NoteStyleRecommendation | null => {
  const normalized = (text || '').toLowerCase().trim()
  if (!normalized) return null

  const scores = NOTE_STYLE_TYPE_VALUES.map(type => ({
    type,
    hits: RECOMMEND_KEYWORDS[type].reduce(
      (count, keyword) => count + (normalized.includes(keyword.toLowerCase()) ? 1 : 0),
      0,
    ),
  }))
  const total = scores.reduce((sum, item) => sum + item.hits, 0)
  if (total <= 0) return null

  const ranked = [...scores].sort((a, b) => b.hits - a.hits)
  const top = ranked[0]
  const second = ranked[1]?.hits || 0
  const score = top.hits / total
  const lead = (top.hits - second) / total
  if (top.hits > 0 && score >= 0.6 && lead >= 0.15) {
    return { type: top.type, score, lead }
  }
  return null
}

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
