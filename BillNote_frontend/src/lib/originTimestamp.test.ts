import { describe, expect, it } from 'vitest'
import {
  buildOriginTimestampUrl,
  findOriginTimestamps,
  linkOriginTimestamps,
  parseTimestampClock,
} from './originTimestamp'

const BILI = 'https://www.bilibili.com/video/BV1xx411c7mD'
const YT = 'https://www.youtube.com/watch?v=abc123'

describe('原文时间戳 → 原片跳转', () => {
  it('解析 mm:ss 与 h:mm:ss', () => {
    expect(parseTimestampClock('00:00')).toBe(0)
    expect(parseTimestampClock('01:01')).toBe(61)
    expect(parseTimestampClock('01:02:30')).toBe(3750)
    expect(parseTimestampClock('99:99')).toBeNull()
  })

  it('兼容 Content:[mm:ss]、Content-[mm:ss] 与小时级写法', () => {
    const src = '*Content:[00:00]* 开头\n*Content-[01:01]* 中段\nContent:[01:02:30] 收尾'
    const out = linkOriginTimestamps(src, BILI, 'bilibili')
    expect(out).toContain(`[原片 @ 00:00](${BILI}?t=0)`)
    expect(out).toContain(`[原片 @ 01:01](${BILI}?t=61)`)
    expect(out).toContain(`[原片 @ 01:02:30](${BILI}?t=3750)`)
    expect(out).not.toContain('Content:')
  })

  it('保留分 P 参数且不会拼出缺 ? 的 &t=', () => {
    const url = buildOriginTimestampUrl(`${BILI}?p=2`, 'bilibili', 61)
    expect(url).toBe(`${BILI}?p=2&t=61`)
  })

  it('YouTube 使用秒+s 参数', () => {
    expect(linkOriginTimestamps('*Content-[01:01]*', YT, 'youtube')).toBe(
      '[原片 @ 01:01](https://www.youtube.com/watch?v=abc123&t=61s)',
    )
  })

  it('抖音/快手只回退原视频页，小红书/小宇宙/本地保持纯文本', () => {
    const dy = 'https://www.douyin.com/video/123'
    expect(buildOriginTimestampUrl(dy, 'douyin', 61)).toBe(dy)
    expect(buildOriginTimestampUrl('https://www.xiaohongshu.com/explore/1', 'xiaohongshu', 61)).toBeNull()
    expect(linkOriginTimestamps('Content:[00:00]', 'https://www.xiaohongshu.com/explore/1', 'xiaohongshu')).toBe(
      'Content:[00:00]',
    )
    expect(linkOriginTimestamps('Content:[00:00]', '', 'local')).toBe('Content:[00:00]')
  })

  it('已转换的 [原片 @ ...] 不会被二次替换；正文时间区间不误伤', () => {
    const converted = `[原片 @ 01:01](${BILI}?t=61)`
    expect(linkOriginTimestamps(converted, BILI, 'bilibili')).toBe(converted)
    expect(linkOriginTimestamps('这段从 00:00 讲到 01:01', BILI, 'bilibili')).toBe(
      '这段从 00:00 讲到 01:01',
    )
  })

  it('findOriginTimestamps 返回精确位置与秒数，供对照模式渲染', () => {
    const tokens = findOriginTimestamps('甲 *Content:[01:01]* 乙', BILI, 'bilibili')
    expect(tokens).toHaveLength(1)
    expect(tokens[0].seconds).toBe(61)
    expect(tokens[0].label).toBe('01:01')
    expect(tokens[0].raw).toBe('*Content:[01:01]*')
    expect(tokens[0].start).toBe(2)
    expect(tokens[0].url).toBe(`${BILI}?t=61`)
  })
})
