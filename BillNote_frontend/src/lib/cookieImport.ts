/**
 * Cookie-Editor「Export → JSON」智能导入（纯前端解析，不上传第三方）。
 *
 * 用户把整段 JSON 粘进来（或拖入 .json 文件），本模块按域名自动认平台、
 * 按白名单挑字段、转成后端要的 `name=value; name=value` 格式。
 * 原始 JSON 不落盘、不写日志；落盘的只有白名单内的键值对。
 */

import { COOKIE_RULES, COOKIE_PLATFORMS, platformOfCookieDomain } from './cookieWhitelist'

export interface CookieImportPlatformResult {
  /** 白名单内实际命中的键值对 */
  pairs: string[]
  /** 命中条数 */
  matchedCount: number
  /** 缺失的必填字段 */
  missingRequired: string[]
}

export interface CookieImportResult {
  byPlatform: Record<string, CookieImportPlatformResult>
  skippedCount: number
  totalCount: number
  /** 解析失败时的中文错误说明 */
  error?: string
}

interface RawCookie {
  name?: unknown
  value?: unknown
  domain?: unknown
}

const emptyResult = (error?: string): CookieImportResult => {
  const byPlatform: Record<string, CookieImportPlatformResult> = {}
  for (const platform of COOKIE_PLATFORMS) {
    byPlatform[platform] = { pairs: [], matchedCount: 0, missingRequired: [] }
  }
  return { byPlatform, skippedCount: 0, totalCount: 0, error }
}

const decodeValue = (value: string): string => {
  try {
    return decodeURIComponent(value)
  } catch {
    return value
  }
}

/** 判断输入是否像 JSON（用于自动切换「智能导入」与「手工输入」模式） */
export const looksLikeCookieJson = (text: string): boolean => {
  const trimmed = text.trim()
  return trimmed.startsWith('[') || trimmed.startsWith('{')
}

/**
 * 解析 Cookie-Editor 导出的 JSON。
 * 兼容：顶层数组、{ cookies: [...] }、单个 Cookie 对象。
 */
export function parseCookieJson(input: string): CookieImportResult {
  const text = (input || '').trim()
  if (!text) return emptyResult('请先粘贴 Cookie-Editor 导出的 JSON，或拖入 .json 文件')

  let parsed: unknown
  try {
    parsed = JSON.parse(text)
  } catch {
    return emptyResult('不是有效的 JSON。请在 Cookie-Editor 点 Export 时选择 JSON 格式')
  }

  const list: unknown[] = Array.isArray(parsed)
    ? parsed
    : parsed && typeof parsed === 'object' && Array.isArray((parsed as { cookies?: unknown }).cookies)
      ? ((parsed as { cookies: unknown[] }).cookies)
      : parsed && typeof parsed === 'object' && 'name' in parsed
        ? [parsed]
        : []

  if (list.length === 0) {
    return emptyResult('JSON 里没有找到 Cookie 条目，请确认导出内容包含 name / value / domain')
  }

  const result = emptyResult()
  result.totalCount = list.length
  // 每个平台按字段名去重（同名保留最后一条，与浏览器 Cookie 覆盖语义一致）
  const picked = new Map<string, Map<string, string>>()
  for (const platform of COOKIE_PLATFORMS) picked.set(platform, new Map())

  for (const item of list) {
    if (!item || typeof item !== 'object') continue
    const raw = item as RawCookie
    const name = String(raw.name || '').trim()
    const domain = String(raw.domain || '')
    const value = decodeValue(String(raw.value ?? '').trim())
    if (!name || !value) continue
    const platform = platformOfCookieDomain(domain)
    if (!platform) continue
    const rule = COOKIE_RULES[platform]
    if (!rule.whitelist.includes(name)) continue
    picked.get(platform)!.set(name, value)
  }

  let matchedTotal = 0
  for (const platform of COOKIE_PLATFORMS) {
    const map = picked.get(platform)!
    const pairs = Array.from(map.entries()).map(([name, value]) => `${name}=${value}`)
    result.byPlatform[platform] = {
      pairs,
      matchedCount: pairs.length,
      missingRequired: COOKIE_RULES[platform].required.filter(name => !map.has(name)),
    }
    matchedTotal += pairs.length
  }
  result.skippedCount = Math.max(0, result.totalCount - matchedTotal)
  return result
}

/** 把某平台命中的键值对拼成后端要求的 Cookie 字符串 */
export const pairsToCookieString = (pairs: string[]): string => pairs.join('; ')

/** 预览用的一句话摘要，讲人话 */
export const summarizeCookieImport = (result: CookieImportResult): string => {
  const parts = COOKIE_PLATFORMS
    .filter(platform => result.byPlatform[platform].matchedCount > 0)
    .map(platform => `${COOKIE_RULES[platform].label} ${result.byPlatform[platform].matchedCount} 条`)
  const prefix = parts.length > 0 ? `识别到 ${parts.join('、')}` : '没有识别到可用字段'
  return `${prefix}，跳过 ${result.skippedCount} 条无关域名或非必要字段`
}
