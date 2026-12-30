import { setDownloaderCookie } from './api'
import { COOKIE_RULES, domainMatches } from './cookieWhitelist'
import type { Platform } from './types'

// 小宇宙不需要 cookie，不进列表
export type CookiePlatform = Exclude<Platform, 'local' | 'xiaoyuzhou'>

export const SUPPORTED_COOKIE_PLATFORMS: CookiePlatform[] = [
  'bilibili',
  'douyin',
  'kuaishou',
  'youtube',
  'xiaohongshu',
]

export interface BrowserCookieResult {
  pairs: string[]
  missingRequired: string[]
}

/** 只按白名单读取必要 Cookie 字段，不整域全量打包。 */
export async function readBrowserCookies(platform: CookiePlatform): Promise<BrowserCookieResult> {
  const rule = COOKIE_RULES[platform]
  const picked = new Map<string, string>()
  for (const domain of rule.domains) {
    const list = await browser.cookies.getAll({ domain })
    for (const c of list) {
      if (!rule.whitelist.includes(c.name)) continue
      if (!rule.domains.some(target => domainMatches(c.domain, target))) continue
      if (!c.value) continue
      picked.set(c.name, c.value)
    }
  }
  const pairs = Array.from(picked.entries()).map(([name, value]) => `${name}=${value}`)
  return { pairs, missingRequired: rule.required.filter(name => !picked.has(name)) }
}

export interface CookieSyncResult {
  ok: boolean
  count: number
  missingRequired: string[]
  error?: string
}

export async function syncCookieToBackend(platform: CookiePlatform): Promise<CookieSyncResult> {
  try {
    const { pairs, missingRequired } = await readBrowserCookies(platform)
    if (pairs.length === 0) {
      return {
        ok: false,
        count: 0,
        missingRequired,
        error: `当前浏览器没有 ${COOKIE_RULES[platform].domains[0]} 的登录态，已保留原配置；请先在浏览器登录该站点`,
      }
    }
    if (missingRequired.length > 0) {
      return {
        ok: false,
        count: pairs.length,
        missingRequired,
        error: `当前浏览器缺少 ${missingRequired.join('、')}，已保留原配置；请先在浏览器登录 ${COOKIE_RULES[platform].domains[0]}`,
      }
    }
    await setDownloaderCookie(platform, pairs.join('; '))
    return { ok: true, count: pairs.length, missingRequired: [] }
  }
  catch (e) {
    return { ok: false, count: 0, missingRequired: [], error: (e as Error).message }
  }
}
