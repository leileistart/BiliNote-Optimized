import { describe, expect, it } from 'vitest'
import { PLATFORM_LABELS, detectPlatform } from '~/logic/platform'

describe('detectPlatform', () => {
  it('识别小红书笔记页与短链', () => {
    expect(detectPlatform('https://www.xiaohongshu.com/explore/66c1f0d9000000001e02a1b2?xsec_token=abc'))
      .toBe('xiaohongshu')
    expect(detectPlatform('https://www.xiaohongshu.com/discovery/item/66c1f0d9000000001e02a1b2'))
      .toBe('xiaohongshu')
    expect(detectPlatform('https://xhslink.com/a/AbCdEf')).toBe('xiaohongshu')
  })

  it('识别小宇宙单集页与短链', () => {
    expect(detectPlatform('https://www.xiaoyuzhoufm.com/episode/66c1f0d9e9d5f1a2b3c4d5e6'))
      .toBe('xiaoyuzhou')
    expect(detectPlatform('https://xyzfm.link/abcdEF')).toBe('xiaoyuzhou')
  })

  it('不相关页面不误判', () => {
    expect(detectPlatform('https://www.xiaohongshu.com/')).toBeNull()
    expect(detectPlatform('https://www.xiaohongshu.com/user/profile/5f1234567890')).toBeNull()
    expect(detectPlatform('https://www.xiaohongshu.com/search_result?keyword=abc')).toBeNull()
    expect(detectPlatform('https://www.xiaoyuzhoufm.com/')).toBeNull()
    expect(detectPlatform('https://www.xiaoyuzhoufm.com/podcast/66c1f0d9e9d5f1a2b3c4d5e6'))
      .toBeNull()
  })

  it('保留原有平台识别', () => {
    expect(detectPlatform('https://www.bilibili.com/video/BV1xx411c7mD')).toBe('bilibili')
    expect(detectPlatform('https://www.youtube.com/watch?v=abc')).toBe('youtube')
    expect(detectPlatform('https://www.douyin.com/video/123')).toBe('douyin')
    expect(detectPlatform('https://www.kuaishou.com/short-video/123')).toBe('kuaishou')
    expect(detectPlatform('https://example.com/video/123')).toBeNull()
    expect(detectPlatform(undefined)).toBeNull()
  })

  it('新平台有展示文案', () => {
    expect(PLATFORM_LABELS.xiaohongshu).toBe('小红书')
    expect(PLATFORM_LABELS.xiaoyuzhou).toBe('小宇宙')
  })
})
