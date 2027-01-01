import { describe, expect, it } from 'vitest'
import { parseFeishuPaste } from './pushPaste'

describe('parseFeishuPaste', () => {
  it('recognizes app id and 32-char app secret from a pasted block', () => {
    const text = 'App ID\ncli_a972ab57f2389cb2\nApp Secret\nq1W2e3R4t5Y6u7I8o9P0a1S2d3F4g5H6'
    const r = parseFeishuPaste(text)
    expect(r.app_id).toBe('cli_a972ab57f2389cb2')
    expect(r.app_secret).toBe('q1W2e3R4t5Y6u7I8o9P0a1S2d3F4g5H6')
  })

  it('recognizes folder link in the same paste', () => {
    const text =
      'cli_a972ab57f2389cb2 q1W2e3R4t5Y6u7I8o9P0a1S2d3F4g5H6 https://my.feishu.cn/drive/folder/LhOXfiqszlY9pndLS3FcMpvxnEd?from=from_copylink'
    const r = parseFeishuPaste(text)
    expect(r.folder_url).toContain('/folder/LhOXfiqszlY9pndLS3FcMpvxnEd')
    expect(r.app_secret).toBe('q1W2e3R4t5Y6u7I8o9P0a1S2d3F4g5H6')
  })

  it('does not confuse a link token with the app secret', () => {
    const r = parseFeishuPaste('https://my.feishu.cn/drive/folder/ABCDEFGHIJKLMNOPQRSTUVWXYZ123456')
    expect(r.folder_url).toBeDefined()
    expect(r.app_secret).toBeUndefined()
  })

  it('returns empty object for unrelated text', () => {
    expect(parseFeishuPaste('hello world')).toEqual({})
    expect(parseFeishuPaste('')).toEqual({})
  })
})
