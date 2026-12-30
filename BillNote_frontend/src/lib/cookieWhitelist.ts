/**
 * 各平台 Cookie 最小必要字段白名单。
 *
 * 桌面端 JSON 智能导入与浏览器插件同步共用同一口径；后端 config.py 的
 * COOKIE_REQUIRED_FIELDS 与 BillNote_extension/src/logic/cookieWhitelist.ts 保持一致。
 * Cookie 等同账号凭证：只取下载确实需要的字段，不整域打包。
 */

export interface CookiePlatformRule {
  label: string
  /** 归属判定的主域（可有多个，如 YouTube 的 SID 实际挂在 google.com 域下） */
  domains: string[]
  /** 允许写入后端的字段名 */
  whitelist: string[]
  /** 缺失时应明确提示用户重新登录的字段 */
  required: string[]
}

export const COOKIE_RULES: Record<string, CookiePlatformRule> = {
  bilibili: {
    label: '哔哩哔哩',
    domains: ['bilibili.com'],
    whitelist: ['SESSDATA', 'bili_jct', 'DedeUserID'],
    required: ['SESSDATA'],
  },
  youtube: {
    label: 'YouTube',
    domains: ['youtube.com', 'google.com'],
    whitelist: ['SID', 'HSID', 'SSID', 'APISID', 'SAPISID'],
    required: [],
  },
  douyin: {
    label: '抖音',
    domains: ['douyin.com'],
    whitelist: ['sessionid', 'ttwid', 'msToken'],
    required: [],
  },
  kuaishou: {
    label: '快手',
    domains: ['kuaishou.com'],
    whitelist: ['did', 'kuaishou.server.web_st', 'userId'],
    required: [],
  },
  xiaohongshu: {
    label: '小红书',
    domains: ['xiaohongshu.com'],
    whitelist: ['web_session', 'a1'],
    required: ['web_session'],
  },
}

export const COOKIE_PLATFORMS = Object.keys(COOKIE_RULES)

/** 按域名找归属平台；域名去掉前导点后等于目标域或以 .目标域 结尾 */
export const platformOfCookieDomain = (domain: string): string | null => {
  const normalized = String(domain || '').toLowerCase().replace(/^\./, '')
  if (!normalized) return null
  for (const [platform, rule] of Object.entries(COOKIE_RULES)) {
    if (rule.domains.some(target => normalized === target || normalized.endsWith(`.${target}`))) {
      return platform
    }
  }
  return null
}
