import { beforeEach, describe, expect, it, vi } from 'vitest'
import {
  attachPrefetch,
  collectPagePrefetch,
  normalizePagePrefetch,
} from '~/logic/prefetch'
import type { GenerateRequest } from '~/logic/types'

const BASE: GenerateRequest = {
  video_url: 'https://www.xiaoyuzhoufm.com/episode/66c1f0d9e9d5f1a2b3c4d5e6',
  platform: 'xiaoyuzhou',
  quality: 'medium',
  provider_id: 'p1',
  model_name: 'm1',
}

const XYZ_PREFETCH = {
  title: '第 100 期：把 AI 用成第二大脑',
  duration: 3610,
  audio_url: 'https://media.xyzcdn.net/abc/episode.m4a',
  podcast: '宇宙电台',
}

const XHS_PREFETCH = {
  note_type: 'images' as const,
  desc: '这周的citywalk路线',
  images: ['https://sns-webpic-qc.xhscdn.com/a.jpg'],
}

describe('attachPrefetch', () => {
  it('小宇宙预取完整时带上 audio meta 与 note_type=audio', () => {
    const body = attachPrefetch(BASE, 'xiaoyuzhou', XYZ_PREFETCH)
    expect(body.note_type).toBe('audio')
    expect(body.prefetched_meta).toEqual(XYZ_PREFETCH)
  })

  it('小红书图文预取完整时带上 desc/images 与 note_type=images', () => {
    const body = attachPrefetch(
      { ...BASE, video_url: 'https://www.xiaohongshu.com/explore/66c1', platform: 'xiaohongshu' },
      'xiaohongshu',
      XHS_PREFETCH,
    )
    expect(body.note_type).toBe('images')
    expect(body.prefetched_meta).toEqual({ desc: XHS_PREFETCH.desc, images: XHS_PREFETCH.images })
  })

  it('预取字段缺失时只透传可空 note_type，不附带 prefetched_meta', () => {
    const body = attachPrefetch(BASE, 'xiaoyuzhou', { ...XYZ_PREFETCH, audio_url: '' })
    expect(body.note_type).toBe('audio')
    expect('prefetched_meta' in body).toBe(false)
  })

  it('小红书未识别出内容形态时 note_type 留空', () => {
    const body = attachPrefetch(BASE, 'xiaohongshu', { note_type: 'images', desc: 'x', images: [] })
    expect(body.note_type).toBeNull()
    expect('prefetched_meta' in body).toBe(false)
  })

  it('其他平台不受影响', () => {
    const body = attachPrefetch({ ...BASE, platform: 'bilibili' }, 'bilibili', XYZ_PREFETCH)
    expect(body.note_type).toBeNull()
    expect('prefetched_meta' in body).toBe(false)
  })

  it('mock 提交请求：命中预取时请求体包含 prefetched_meta，字段缺失时不含该键', async () => {
    const fetchMock = vi.fn(async (_url: string, _init?: RequestInit) => ({
      ok: true,
      json: async () => ({ code: 0, msg: 'ok', data: { task_id: 'task-1' } }),
    }))

    async function submit(prefetch: unknown) {
      const body = attachPrefetch(BASE, 'xiaoyuzhou', prefetch)
      await fetchMock('http://localhost:8483/api/generate_note', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      })
      const init = fetchMock.mock.calls.at(-1)![1]
      return JSON.parse(init!.body as string)
    }

    const hit = await submit(XYZ_PREFETCH)
    expect(hit.prefetched_meta.audio_url).toBe(XYZ_PREFETCH.audio_url)
    expect(hit.note_type).toBe('audio')

    const miss = await submit(null)
    expect(miss).not.toHaveProperty('prefetched_meta')
    expect(miss.note_type).toBe('audio')
  })
})

describe('normalizePagePrefetch', () => {
  it('消息传回的数据会按平台重新校验', () => {
    expect(normalizePagePrefetch('xiaoyuzhou', XYZ_PREFETCH)).toEqual(XYZ_PREFETCH)
    expect(normalizePagePrefetch('xiaoyuzhou', { title: 'x' })).toBeNull()
    expect(normalizePagePrefetch('xiaohongshu', XHS_PREFETCH)).toEqual(XHS_PREFETCH)
    expect(normalizePagePrefetch('xiaohongshu', { ...XHS_PREFETCH, note_type: 'video', images: [] })).toBeNull()
    expect(normalizePagePrefetch('bilibili', XYZ_PREFETCH)).toBeNull()
  })
})

describe('collectPagePrefetch', () => {
  beforeEach(() => {
    document.head.innerHTML = ''
    document.body.innerHTML = ''
  })

  it('小宇宙单集页读取 __NEXT_DATA__', () => {
    const script = document.createElement('script')
    script.id = '__NEXT_DATA__'
    script.type = 'application/json'
    script.textContent = JSON.stringify({
      props: {
        pageProps: {
          episode: {
            title: '第 100 期',
            duration: 3610,
            enclosure: { url: 'https://media.xyzcdn.net/abc/episode.m4a' },
            podcast: { title: '宇宙电台' },
          },
        },
      },
    })
    document.body.appendChild(script)

    expect(collectPagePrefetch(BASE.video_url, document)).toMatchObject({ podcast: '宇宙电台' })
  })

  it('不支持的页面直接返回 null', () => {
    expect(collectPagePrefetch('https://www.bilibili.com/video/BV1xx411c7mD', document)).toBeNull()
  })
})
