import { beforeEach, describe, expect, it } from 'vitest'
import {
  isCompleteXiaoyuzhouPrefetch,
  parseXiaoyuzhouNextData,
  readXiaoyuzhouPrefetch,
} from '~/logic/xiaoyuzhou-prefetch'

function nextData(overrides: Record<string, unknown> = {}) {
  return {
    props: {
      pageProps: {
        episode: {
          eid: '66c1f0d9e9d5f1a2b3c4d5e6',
          title: '第 100 期：把 AI 用成第二大脑',
          duration: 3610,
          enclosure: { url: 'https://media.xyzcdn.net/abc/episode.m4a' },
          podcast: { pid: 'p1', title: '宇宙电台' },
          ...overrides,
        },
      },
    },
  }
}

describe('xiaoyuzhou-prefetch', () => {
  beforeEach(() => {
    document.head.innerHTML = ''
    document.body.innerHTML = ''
  })

  it('从 __NEXT_DATA__ 解析出完整预取信息', () => {
    expect(parseXiaoyuzhouNextData(nextData())).toEqual({
      title: '第 100 期：把 AI 用成第二大脑',
      duration: 3610,
      audio_url: 'https://media.xyzcdn.net/abc/episode.m4a',
      podcast: '宇宙电台',
    })
  })

  it('页面内读取 script#__NEXT_DATA__', () => {
    const script = document.createElement('script')
    script.id = '__NEXT_DATA__'
    script.type = 'application/json'
    script.textContent = JSON.stringify(nextData())
    document.body.appendChild(script)

    expect(readXiaoyuzhouPrefetch(document)?.audio_url).toBe('https://media.xyzcdn.net/abc/episode.m4a')
  })

  it('字段缺失时不产出，等后端走原流程', () => {
    expect(parseXiaoyuzhouNextData(nextData({ duration: 0 }))).toBeNull()
    expect(parseXiaoyuzhouNextData(nextData({ enclosure: {} }))).toBeNull()
    expect(parseXiaoyuzhouNextData(nextData({ podcast: {} }))).toBeNull()
    expect(parseXiaoyuzhouNextData({ props: { pageProps: {} } })).toBeNull()
    expect(parseXiaoyuzhouNextData(null)).toBeNull()
  })

  it('script 不存在或 JSON 坏了都静默返回 null', () => {
    expect(readXiaoyuzhouPrefetch(document)).toBeNull()

    const script = document.createElement('script')
    script.id = '__NEXT_DATA__'
    script.type = 'application/json'
    script.textContent = '{not json'
    document.body.appendChild(script)
    expect(readXiaoyuzhouPrefetch(document)).toBeNull()
  })

  it('完整性校验拒绝伪装数据', () => {
    expect(isCompleteXiaoyuzhouPrefetch({ title: 'a', duration: 1, audio_url: 'ftp://x', podcast: 'p' })).toBe(false)
    expect(isCompleteXiaoyuzhouPrefetch({ title: 'a', duration: 1, audio_url: 'https://x', podcast: '' })).toBe(false)
    expect(isCompleteXiaoyuzhouPrefetch({ title: 'a', duration: 1, audio_url: 'https://x', podcast: 'p' })).toBe(true)
  })
})
