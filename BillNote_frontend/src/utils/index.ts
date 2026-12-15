// 解析URL
export function parseUrl(url: string): { protocol: string, host: string, path: string } {
  const urlObj = new URL(url);
  return {
    protocol: urlObj.protocol,
    host: urlObj.host,
    path: urlObj.pathname
  };
}

/* -------------------- 视频链接解析 -------------------- */

/** 平台 → 域名（含 App 分享出来的短链域名） */
const PLATFORM_HOSTS: Record<string, string[]> = {
  bilibili: ['bilibili.com', 'b23.tv', 'bili2233.cn', 'bilibili.tv'],
  youtube: ['youtube.com', 'youtu.be', 'youtube-nocookie.com'],
  douyin: ['douyin.com', 'iesdouyin.com'],
  kuaishou: ['kuaishou.com', 'gifshow.com', 'chenzhongtech.com'],
  xiaohongshu: ['xiaohongshu.com', 'xhslink.com'],
  xiaoyuzhou: ['xiaoyuzhoufm.com', 'xiaoyuzhou.com'],
}

/**
 * 从一段「分享文案」里提取第一个 http(s) 链接。
 * 例：「【标题】 https://b23.tv/xxxxx 复制打开」→ https://b23.tv/xxxxx
 */
export function extractFirstUrl(text: string): string | null {
  if (!text) return null
  const matched = text.match(/https?:\/\/[^\s"'<>，。！？、；：）】]+/i)
  if (!matched) return null
  // 去掉链接末尾粘上的英文标点
  return matched[0].replace(/[.,;:!?'")\]}]+$/, '')
}

/** 根据链接判断视频平台，识别不出返回 null（如本地路径、其他站点） */
export function detectPlatform(url: string): string | null {
  const raw = extractFirstUrl(url) || url.trim()
  if (!raw) return null
  let host = ''
  try {
    host = new URL(/^https?:\/\//i.test(raw) ? raw : `https://${raw}`).hostname.toLowerCase()
  }
  catch {
    return null
  }
  for (const [platform, hosts] of Object.entries(PLATFORM_HOSTS)) {
    if (hosts.some(h => host === h || host.endsWith(`.${h}`))) return platform
  }
  return null
}
