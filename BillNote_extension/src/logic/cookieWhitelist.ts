/**
 * 各平台 Cookie 最小必要字段白名单（与桌面端 cookieWhitelist.ts、后端 config.py 保持一致）。
 * 浏览器插件只按白名单读取目标站 Cookie，不整域打包、不上传原始 JSON。
 */
export interface CookiePlatformRule {
  label: string
  domains: string[]
  whitelist: string[]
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

export const domainMatches = (domain: string, target: string): boolean => {
  const d = String(domain || '').toLowerCase().replace(/^\./, '')
  return d === target || d.endsWith(`.${target}`)
}
