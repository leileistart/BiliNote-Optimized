import { beforeEach, describe, expect, it } from 'vitest'
import {
  parseXiaohongshuInitialState,
  readXiaohongshuPrefetch,
} from '~/logic/xiaohongshu-prefetch'

function noteDetail(overrides: Record<string, unknown> = {}) {
  return {
    note: {
      noteDetailMap: {
        '66c1f0d9000000001e02a1b2': {
          note: {
            noteId: '66c1f0d9000000001e02a1b2',
            type: 'normal',
            title: '周末去哪里',
            desc: '这周的citywalk路线整理好了',
            imageList: [
              { urlDefault: 'https://sns-webpic-qc.xhscdn.com/a.jpg' },
              { url: '//sns-webpic-qc.xhscdn.com/b.jpg', infoList: [{ url: 'https://sns-webpic-qc.xhscdn.com/c.jpg' }] },
            ],
            ...overrides,
          },
        },
      },
    },
  }
}

describe('xiaohongshu-prefetch', () => {
  beforeEach(() => {
    document.head.innerHTML = ''
    document.body.innerHTML = ''
  })

  it('解析 noteDetailMap 的图文笔记', () => {
    expect(parseXiaohongshuInitialState(noteDetail())).toEqual({
      note_type: 'images',
      desc: '这周的citywalk路线整理好了',
      images: [
        'https://sns-webpic-qc.xhscdn.com/a.jpg',
        'https://sns-webpic-qc.xhscdn.com/b.jpg',
        'https://sns-webpic-qc.xhscdn.com/c.jpg',
      ],
    })
  })

  it('视频笔记标记为 video', () => {
    const parsed = parseXiaohongshuInitialState(noteDetail({
      type: 'video',
      imageList: [{ urlDefault: 'https://sns-webpic-qc.xhscdn.com/cover.jpg' }],
    }))
    expect(parsed?.note_type).toBe('video')
  })

  it('兼容旧版 noteData 结构', () => {
    const parsed = parseXiaohongshuInitialState({
      noteData: {
        data: {
          noteData: {
            type: 'normal',
            desc: '旧版结构',
            imageList: [{ url: 'https://sns-webpic-qc.xhscdn.com/old.jpg' }],
          },
        },
      },
    })
    expect(parsed).toEqual({
      note_type: 'images',
      desc: '旧版结构',
      images: ['https://sns-webpic-qc.xhscdn.com/old.jpg'],
    })
  })

  it('从内联 script 读取 window.__INITIAL_STATE__', () => {
    const script = document.createElement('script')
    script.textContent = `window.__INITIAL_STATE__=${JSON.stringify(noteDetail())};`
    document.body.appendChild(script)

    expect(readXiaohongshuPrefetch(document)?.images).toHaveLength(3)
  })

  it('缺少图片或结构不认识时静默回落', () => {
    expect(parseXiaohongshuInitialState(noteDetail({ imageList: [] }))).toBeNull()
    expect(parseXiaohongshuInitialState({ foo: 'bar' })).toBeNull()
    expect(readXiaohongshuPrefetch(document)).toBeNull()

    const script = document.createElement('script')
    script.textContent = 'window.__INITIAL_STATE__=undefined'
    document.body.appendChild(script)
    expect(readXiaohongshuPrefetch(document)).toBeNull()
  })
})
