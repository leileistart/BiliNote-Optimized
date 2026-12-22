/**
 * 书面原文（verbatim）的展示口径。
 *
 * 后端只会给出 status / reason / message / error / qa.warnings 这些原始字段，
 * 界面上要讲的话统一在这里折算：笔记库列表的四态标签、skipped 的原因、
 * partial 的降级说明、失败时的中文说明 + 错误码，以及超长原文的存储保护。
 */
import type { VerbatimNote } from '@/types/workspace'

/** 与后端 / spec 2.6 一致：超过这个字符数不再内联 markdown，只留 file。 */
export const VERBATIM_INLINE_MARKDOWN_LIMIT = 200_000

export type VerbatimStateKey = 'ok' | 'partial' | 'failed' | 'none'

export interface VerbatimStateView {
  key: VerbatimStateKey
  label: string
  /** 与工作台状态徽章同一套配色 */
  className: string
}

const STATE_STYLES: Record<VerbatimStateKey, string> = {
  ok: 'bg-emerald-500/15 text-emerald-600 dark:text-emerald-400',
  partial: 'bg-amber-500/15 text-amber-600 dark:text-amber-400',
  failed: 'bg-red-500/15 text-red-600 dark:text-red-400',
  none: 'bg-muted text-muted-foreground',
}

const STATE_LABELS: Record<VerbatimStateKey, string> = {
  ok: '有原文',
  partial: '原文降级',
  failed: '原文失败',
  none: '无原文',
}

/** 窄屏下「原文参照」按钮的短标签：不能和原文 tab 的「原文」撞名。 */
export const TRANSCRIPT_BUTTON_NARROW_LABEL = '转写'
export const VERBATIM_TAB_NARROW_LABEL = '原文'

export interface VerbatimTabView {
  visible: boolean
  disabled: boolean
  spinner: boolean
  label: string
  narrowLabel: string
  hint: string
  /** 原文是线性结构，原文视图下思维导图直接隐藏 */
  showMindmap: boolean
}

/**
 * 总结 / 书面原文切换控件的展示决策：
 * 生成中也要出现（禁用 + spinner），失败禁用但保留重试入口。
 */
export function verbatimTabView(input: {
  status?: string | null
  generating?: boolean
  viewTab?: 'summary' | 'verbatim'
}): VerbatimTabView {
  const status = String(input.status || '').trim().toLowerCase()
  const generating = Boolean(input.generating)
  const failed = status === 'failed'
  const visible = generating || ['ok', 'partial', 'failed'].includes(status)

  return {
    visible,
    disabled: generating || failed,
    spinner: generating,
    label: generating ? '书面原文生成中' : '书面原文',
    narrowLabel: generating ? '生成中' : VERBATIM_TAB_NARROW_LABEL,
    hint: generating
      ? '总结完成后整理原文'
      : failed
        ? '原文生成失败，点右侧重试'
        : '查看书面化逐字稿',
    showMindmap: input.viewTab !== 'verbatim' && !generating,
  }
}

/** 笔记库列表的原文四态：有原文 / 部分降级 / 失败 / 无原文。 */
export function verbatimLibraryState(
  verbatimStatus?: string | null,
  hasVerbatim?: boolean,
): VerbatimStateView {
  const status = String(verbatimStatus || '').trim().toLowerCase()
  let key: VerbatimStateKey = 'none'
  if (status === 'partial') key = 'partial'
  else if (status === 'failed') key = 'failed'
  else if (status === 'ok' || (hasVerbatim && !status)) key = 'ok'
  return { key, label: STATE_LABELS[key], className: STATE_STYLES[key] }
}

/** skipped 的四种 reason → 一句用户能懂的话（后端 message 作为补充说明）。 */
const SKIPPED_TITLES: Record<string, string> = {
  disabled: '书面原文已在服务端关闭，只生成总结',
  images: '图文笔记本身已是文字，不再生成书面原文',
  source_too_short: '转写内容太短，没有生成书面原文',
  over_limit: '转写内容超过上限，没有生成书面原文',
}

const SKIPPED_FALLBACK = '本次没有生成书面原文，只能查看总结'

export function verbatimSkippedTitle(reason?: string | null, message?: string | null): string {
  const key = String(reason || '').trim()
  const title = SKIPPED_TITLES[key]
  if (title) return title
  // 后端可能只给 message（例如新增的 reason），中文 message 本身就是可读说明
  const text = String(message || '').trim()
  return text || SKIPPED_FALLBACK
}

/** qa.warnings 是后端质量校验的逐条说明，去重后给详情页展开用。 */
export function verbatimWarnings(verbatim?: VerbatimNote | null): string[] {
  const raw = verbatim?.qa?.warnings
  if (!Array.isArray(raw)) return []
  const list = raw
    .map(item => (typeof item === 'string' ? item.trim() : ''))
    .filter(Boolean)
  return Array.from(new Set(list))
}

/** 后端异常原文里能识别的类别 → 稳定的前端错误码。 */
export function verbatimErrorCode(error?: string | null, fallback?: string | number): string {
  const text = String(error || '').toLowerCase()
  if (text.includes('timeout') || text.includes('timed out')) return 'VERBATIM_E_TIMEOUT'
  if (
    text.includes('401') ||
    text.includes('403') ||
    text.includes('unauthorized') ||
    text.includes('api key') ||
    text.includes('authentication')
  ) {
    return 'VERBATIM_E_AUTH'
  }
  if (text.includes('429') || text.includes('rate limit') || text.includes('quota')) {
    return 'VERBATIM_E_RATE_LIMIT'
  }
  if (text.includes('json') || text.includes('parse') || text.includes('结构化')) {
    return 'VERBATIM_E_PARSE'
  }
  if (fallback !== undefined && fallback !== null && String(fallback).trim()) {
    return `VERBATIM_E_${String(fallback).trim().toUpperCase()}`
  }
  return 'VERBATIM_E_UNKNOWN'
}

const ERROR_SUGGESTIONS: Record<string, string> = {
  VERBATIM_E_TIMEOUT: '模型响应超时，可以稍后重试原文',
  VERBATIM_E_AUTH: '模型密钥或权限有问题，请到「设置 → 模型供应商」检查后重试',
  VERBATIM_E_RATE_LIMIT: '模型额度或频率受限，等一会儿再重试',
  VERBATIM_E_PARSE: '模型返回的内容无法解析，重试通常能恢复',
  VERBATIM_E_UNKNOWN: '可以重试原文；若持续失败请查看错误详情',
}

export interface VerbatimFailureCopy {
  code: string
  /** 给 toast 的一句话：中文说明 + 错误码，绝不带后端异常原文 */
  message: string
  /** 可折叠展示的原始错误，只在详情里出现 */
  detail: string
}

/**
 * 原文失败文案：toast 只用 message（中文 + 错误码），
 * 原始异常放在 detail 里由页面折叠展示，避免把英文堆栈喷给用户。
 */
export function verbatimFailureCopy(
  error?: string | null,
  options?: { code?: string | number; fallbackMessage?: string },
): VerbatimFailureCopy {
  const detail = String(error || '').trim()
  const code = verbatimErrorCode(detail, options?.code)
  const suggestion = ERROR_SUGGESTIONS[code] || ERROR_SUGGESTIONS.VERBATIM_E_UNKNOWN
  const message =
    options?.fallbackMessage || `书面原文生成失败（${code}）。${suggestion}`
  return { code, message, detail }
}

/** 重试接口本身报错时（网络 / 409 / 后端 msg）同样只给中文 + 错误码。 */
export function verbatimRetryFailureCopy(error: unknown): VerbatimFailureCopy {
  const payload = (error && typeof error === 'object' ? error : {}) as {
    msg?: unknown
    message?: unknown
    data?: { message?: unknown }
    code?: string | number
    status?: string | number
    response?: { status?: number }
  }
  const detail = String(payload.msg || payload.message || payload.data?.message || '').trim()
  const copy = verbatimFailureCopy(detail, {
    code: payload.code ?? payload.status ?? payload.response?.status,
    fallbackMessage: '重试书面原文失败',
  })
  return {
    ...copy,
    message: `重试书面原文失败（${copy.code}）。${ERROR_SUGGESTIONS[copy.code] || ERROR_SUGGESTIONS.VERBATIM_E_UNKNOWN}`,
  }
}

export interface VerbatimNoticeView {
  tone: 'info' | 'warning' | 'error'
  title: string
  /** 补充说明（后端 message / 降级块数 / 文件路径） */
  detail?: string
  /** 失败错误码 */
  code?: string
  /** 原始异常或质量告警，折叠后展示 */
  expanded?: string[]
}

/** 页面顶部提示：failed / partial / skipped / 超长未内联 各给一句用户能懂的话。 */
export function describeVerbatim(verbatim?: VerbatimNote | null): VerbatimNoticeView | null {
  if (!verbatim) return null
  const status = String(verbatim.status || '').trim().toLowerCase()
  const warnings = verbatimWarnings(verbatim)

  if (status === 'failed') {
    const failure = verbatimFailureCopy(verbatim.error)
    return {
      tone: 'error',
      title: failure.message,
      detail: '总结不受影响；可以点右上角「重试原文」单独重跑。',
      code: failure.code,
      expanded: failure.detail ? [failure.detail, ...warnings] : warnings,
    }
  }

  if (status === 'skipped') {
    const message = String(verbatim.message || '').trim()
    const title = verbatimSkippedTitle(verbatim.reason, message)
    return {
      tone: 'info',
      title,
      detail: message && message !== title ? message : undefined,
    }
  }

  const markdown = typeof verbatim.markdown === 'string' ? verbatim.markdown : ''
  const oversized = Boolean(verbatim.markdown_omitted) || markdown.length > VERBATIM_INLINE_MARKDOWN_LIMIT
  if (!markdown && oversized) {
    return {
      tone: 'info',
      title: '原文超过 20 万字符，未在这里内联展示',
      detail: verbatim.file ? `全文已保存到：${verbatim.file}` : '全文已保存到服务端文件，可在导出记录里查看路径',
    }
  }

  if (status === 'partial') {
    const degraded = Array.isArray(verbatim.degraded_blocks) ? verbatim.degraded_blocks.length : 0
    const ratio = typeof verbatim.ratio === 'number' ? Math.round(verbatim.ratio * 100) : null
    const parts = [
      degraded > 0 ? `${degraded} 个段落整理失败，已用轻度清洗兜底` : '部分段落未完全达标',
      ratio !== null ? `信息保留率 ${ratio}%` : '',
    ].filter(Boolean)
    return {
      tone: 'warning',
      title: '书面原文已生成，但有部分降级',
      detail: parts.join(' · '),
      expanded: warnings,
    }
  }

  // ok 但带质量告警：给详情入口，不打扰阅读
  if (warnings.length > 0) {
    return {
      tone: 'info',
      title: '书面原文已生成，质量校验有提示',
      expanded: warnings,
    }
  }

  return null
}

/**
 * 持久化保护：超过 20 万字符的原文不写进 IndexedDB（只保留 file 路径），
 * 否则长视频每次轮询都要把整篇原文写一遍本地存储。
 */
export function sanitizeVerbatimForStorage(
  verbatim?: VerbatimNote | null,
): VerbatimNote | null {
  if (!verbatim) return null
  const markdown = typeof verbatim.markdown === 'string' ? verbatim.markdown : null
  if (!markdown || markdown.length <= VERBATIM_INLINE_MARKDOWN_LIMIT) return verbatim
  return { ...verbatim, markdown: null, markdown_omitted: true }
}
