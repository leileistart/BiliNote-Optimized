import type { Platform } from './types'

// 小红书笔记页：/explore/<id>、/discovery/item/<id>；xhslink.com 短链一律视为笔记
const XIAOHONGSHU_RE = /(?:^|[./])xiaohongshu\.com\/(?:explore|discovery\/item)\//i
const XIAOHONGSHU_SHORT_RE = /(?:^|[./])xhslink\.com\//i
// 小宇宙单集页：/episode/<id>；xyzfm.link 短链
const XIAOYUZHOU_RE = /(?:^|[./])xiaoyuzhoufm\.com\/episode\//i
const XIAOYUZHOU_SHORT_RE = /(?:^|[./])xyzfm\.link\//i

// 与 backend/app/validators/video_url_validator.py 保持一致
export function detectPlatform(url: string | undefined | null): Platform | null {
  if (!url)
    return null
  if (/bilibili\.com\/video\//.test(url))
    return 'bilibili'
  if (/(youtube\.com\/watch|youtu\.be\/)/.test(url))
    return 'youtube'
  if (url.includes('douyin'))
    return 'douyin'
  if (url.includes('kuaishou'))
    return 'kuaishou'
  // 只认笔记/单集页，避免在首页、个人页等不相关页面挂悬浮按钮
  if (XIAOHONGSHU_RE.test(url) || XIAOHONGSHU_SHORT_RE.test(url))
    return 'xiaohongshu'
  if (XIAOYUZHOU_RE.test(url) || XIAOYUZHOU_SHORT_RE.test(url))
    return 'xiaoyuzhou'
  return null
}

export const PLATFORM_LABELS: Record<Platform, string> = {
  bilibili: '哔哩哔哩',
  youtube: 'YouTube',
  douyin: '抖音',
  kuaishou: '快手',
  xiaohongshu: '小红书',
  xiaoyuzhou: '小宇宙',
  local: '本地',
}
