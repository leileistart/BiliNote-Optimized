/**
 * 长图海报内容抽取（产品评审 2026-12-31 后的重构版）。
 *
 * 旧版只把正文的 `##` 标题按顺序平铺成 01–06 目录卡：没有价值主张、没有步骤关系、
 * 标题双编号（「一、」+ 01）、英文术语无解释、超 6 节静默丢弃。
 * 新版从正文里抽四段式素材：
 *   ① 价值主张（一句话导语，可编辑）
 *   ② 主线要点（每条 = 干净标题 + 一句要点，可编辑 / 可勾选）
 *   ③ 模板自动判别（flow 流程步骤 / keypoints 核心要点）
 *   ④ 干净来源（去追踪参数、取 BV 号、日期）
 */

export const POSTER_MAX_POINTS = 8

export interface PosterPoint {
  id: string
  /** 去掉序号前缀 / 英文转括号后的标题 */
  heading: string
  /** 一句话要点（正文首句 / **用途**：后的内容），可为空 */
  text: string
}

export interface PosterSourceMeta {
  title: string
  platform?: string
  videoUrl?: string
  createdAt?: string
}

export interface PosterContent {
  summary: string
  points: PosterPoint[]
  /** 正文小节总数（用于提示「已取前 N 节」） */
  totalSections: number
  template: 'flow' | 'keypoints'
  /** 清洗后的来源链接（无 spm / vd_source 追踪参数） */
  cleanUrl: string
  /** 视频号（BVxxxx / avxxxx），没有为空 */
  videoId: string
  /** 2026-12-30 */
  dateLabel: string
}

const stripMd = (s: string): string =>
  s
    .replace(/!\[[^\]]*\]\([^)]*\)/g, '')
    .replace(/\[([^\]]*)\]\([^)]*\)/g, '$1')
    .replace(/[*_`~]/g, '')
    .replace(/\s+/g, ' ')
    .trim()

/** 去掉中文序号 / 数字序号 / 「第 N 步」前缀 */
const stripSerial = (s: string): string =>
  s
    .replace(/^[（(]?[一二三四五六七八九十百零]+[)）、.．:：]\s*/, '')
    .replace(/^\d+\s*[.、)）:：]\s*/, '')
    .replace(/^第[一二三四五六七八九十百零\d]+[步章节部分讲条][、.．:：]?\s*/, '')
    .trim()

/** 英文技能名前置 → 中文主标题（英文括号标注）：`setup：初始化环境` → `初始化环境（setup）` */
const reorderEnglishTerm = (s: string): string => {
  const m = s.match(/^([A-Za-z][A-Za-z0-9 _/&+.-]{0,22})\s*[：:]\s*(.+)$/)
  if (!m) return s
  const term = m[1].trim()
  const rest = m[2].trim()
  if (!rest) return s
  return `${rest}（${term}）`
}

export const cleanPosterHeading = (raw: string): string => {
  let s = stripMd(raw)
  s = stripSerial(s)
  s = reorderEnglishTerm(s)
  // 尾部冒号清理
  s = s.replace(/[：:]\s*$/, '').trim()
  return s || stripMd(raw)
}

/** 取一句话：截到第一个句末标点或最大长度 */
const toSentence = (text: string, max = 52): string => {
  const clean = stripMd(text)
  if (!clean) return ''
  // 允许短句（如「初始化环境。」只有 5 字）——下限放到 2 字
  const m = clean.match(/^(.{2,}?)[。！？!?；;]/)
  let s = m ? m[1] : clean
  if (s.length > max) s = `${s.slice(0, max - 1).replace(/[，,、\s]+$/, '')}…`
  return s.trim()
}

const PREFERRED_LABELS = [
  '一句话',
  '定义',
  '用途',
  '核心',
  '结论',
  '本质',
  '目标',
  '是什么',
  '作用',
  '解决什么问题',
  '解决',
]

interface RawSection {
  rawTitle: string
  body: string[]
}

const splitSections = (markdown: string): RawSection[] => {
  const lines = (markdown || '').split(/\r?\n/)
  // 优先二级标题；没有二级就用三级
  const hasH2 = lines.some(l => /^##\s+/.test(l.trim()))
  const headRe = hasH2 ? /^##\s+(.+)$/ : /^###\s+(.+)$/
  const sections: RawSection[] = []
  let cur: RawSection | null = null
  for (const line of lines) {
    const s = line.trim()
    const m = s.match(headRe)
    if (m) {
      if (cur) sections.push(cur)
      cur = { rawTitle: m[1].trim(), body: [] }
      continue
    }
    if (!cur) continue // 第一个小节前的内容（H1/来源链接）不算正文
    if (s) cur.body.push(s)
  }
  if (cur) sections.push(cur)
  return sections
}

const findLabeledLine = (body: string[], preferredOnly: boolean): string => {
  for (const line of body) {
    const m = line.match(/^\*\*(.+?)\*\*\s*[：:]\s*(.+)$/)
    if (!m) continue
    if (preferredOnly && !PREFERRED_LABELS.some(k => m[1].includes(k))) continue
    const val = m[2].trim()
    if (val) return val
  }
  return ''
}

const firstPlainParagraph = (body: string[]): string => {
  for (const line of body) {
    if (/^([-*+]|\d+[.、)])\s+/.test(line)) continue
    if (line.startsWith('#') || line.startsWith('|') || line.startsWith('>')) continue
    if (/^\*\*.+?\*\*\s*[：:]/.test(line)) continue
    const candidate = stripMd(line)
    if (candidate.length >= 8) return candidate
  }
  return ''
}

const firstListItem = (body: string[]): string => {
  for (const line of body) {
    const m = line.match(/^(?:[-*+]|\d+[.、)])\s+(.+)$/)
    if (m) {
      const candidate = stripMd(m[1])
      if (candidate.length >= 6) return candidate
    }
  }
  return ''
}

/** 为一个小节抽「一句话要点」：优先 **用途/定义/结论** 这类标签行，其次首段，再次首条列表 */
export const extractPointText = (body: string[]): string => {
  const preferred = findLabeledLine(body, true)
  if (preferred) return toSentence(preferred)
  const plain = firstPlainParagraph(body)
  if (plain) return toSentence(plain)
  const anyLabeled = findLabeledLine(body, false)
  if (anyLabeled) return toSentence(anyLabeled)
  const item = firstListItem(body)
  if (item) return toSentence(item)
  return ''
}

/** 价值主张：优先从第一节（通常是「概览/结论」）抽一句导语，其次才往后面的小节找 */
export const extractSummary = (markdown: string, sections: RawSection[]): string => {
  const first = sections[0]
  if (first) {
    const labeled = findLabeledLine(first.body, true)
    if (labeled) return toSentence(labeled, 72)
    const plain = firstPlainParagraph(first.body)
    if (plain) return toSentence(plain, 72)
  }
  for (const sec of sections.slice(1)) {
    const labeled = findLabeledLine(sec.body, true)
    if (labeled) return toSentence(labeled, 72)
    const plain = firstPlainParagraph(sec.body)
    if (plain) return toSentence(plain, 72)
  }
  // 无小节（观点短文）：取 H1 下第一段
  const lines = (markdown || '').split(/\r?\n/).map(l => l.trim())
  const firstContent = lines.find(l => l && !l.startsWith('#') && !l.startsWith('来源'))
  return firstContent ? toSentence(firstContent, 72) : ''
}

const detectTemplate = (sections: RawSection[]): 'flow' | 'keypoints' => {
  if (sections.length < 3) return 'keypoints'
  const serial = sections.filter(s =>
    /^[（(]?[一二三四五六七八九十百零]+[)）、.．:：]/.test(s.rawTitle) ||
    /^\d+\s*[.、)）:：]/.test(s.rawTitle) ||
    /^第[一二三四五六七八九十百零\d]+[步章节部分]/.test(s.rawTitle),
  ).length
  // 六成以上标题带序号 → 当成有先后顺序的流程
  return serial >= sections.length * 0.6 ? 'flow' : 'keypoints'
}

/** 清洗视频链接：去掉 spm_id_from / vd_source 等追踪参数 */
export const cleanSourceUrl = (url: string | undefined, trackers?: string[]): string => {
  const raw = (url || '').trim()
  if (!raw) return ''
  try {
    const u = new URL(raw)
    for (const key of ['spm_id_from', 'vd_source', 'spm', 'from', 'from_source', 'share_source', 'trackid', 'share_medium']) {
      u.searchParams.delete(key)
    }
    if (trackers) for (const key of trackers) u.searchParams.delete(key)
    return u.toString().replace(/\?$/, '')
  } catch {
    // 不是合法 URL：粗暴截掉 ? 之后
    return raw.split('?')[0]
  }
}

export const extractVideoId = (url: string | undefined): string => {
  const m = (url || '').match(/(BV[0-9A-Za-z]{10}|av\d+)/)
  return m ? m[1] : ''
}

const toDateLabel = (raw?: string): string => {
  const s = (raw || '').trim()
  const m = s.match(/^(\d{4})-(\d{2})-(\d{2})/)
  if (m) return `${m[1]}-${m[2]}-${m[3]}`
  return ''
}

export const extractPosterContent = (markdown: string, meta: PosterSourceMeta): PosterContent => {
  const sections = splitSections(markdown)
  const points: PosterPoint[] = sections.slice(0, POSTER_MAX_POINTS).map((sec, idx) => ({
    id: `p${idx}`,
    heading: cleanPosterHeading(sec.rawTitle),
    text: extractPointText(sec.body),
  }))
  return {
    summary: extractSummary(markdown, sections),
    points,
    totalSections: sections.length,
    template: detectTemplate(sections),
    cleanUrl: cleanSourceUrl(meta.videoUrl),
    videoId: extractVideoId(meta.videoUrl),
    dateLabel: toDateLabel(meta.createdAt),
  }
}
