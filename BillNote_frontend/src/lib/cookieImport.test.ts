import { describe, expect, it } from 'vitest'
import { looksLikeCookieJson, parseCookieJson, pairsToCookieString, summarizeCookieImport } from './cookieImport'

const cookie = (name: string, value: string, domain: string) => ({ name, value, domain })

describe('Cookie-Editor JSON 智能导入', () => {
  it('按域名认平台、只留白名单字段、跳过无关域名', () => {
    const json = JSON.stringify([
      cookie('SESSDATA', 'abc%20def', '.bilibili.com'),
      cookie('bili_jct', 'jct', '.bilibili.com'),
      cookie('DedeUserID', '123', 'bilibili.com'),
      cookie('buvid3', 'ignored', '.bilibili.com'),
      cookie('_ga', 'tracker', '.google-analytics.com'),
    ])
    const result = parseCookieJson(json)
    expect(result.error).toBeUndefined()
    expect(result.totalCount).toBe(5)
    expect(result.skippedCount).toBe(2)
    expect(result.byPlatform.bilibili.missingRequired).toEqual([])
    expect(pairsToCookieString(result.byPlatform.bilibili.pairs)).toBe(
      'SESSDATA=abc def; bili_jct=jct; DedeUserID=123',
    )
    expect(result.byPlatform.youtube.matchedCount).toBe(0)
  })

  it('一段 JSON 自动分发多平台，并支持 { cookies: [...] } 变体', () => {
    const json = JSON.stringify({
      cookies: [
        cookie('SESSDATA', 's', '.bilibili.com'),
        cookie('web_session', 'ws', '.xiaohongshu.com'),
        cookie('a1', 'a1v', '.xiaohongshu.com'),
        cookie('SID', 'sid', '.google.com'),
        cookie('sessionid', 'dy', '.douyin.com'),
        cookie('kuaishou.server.web_st', 'ks', '.kuaishou.com'),
      ],
    })
    const r = parseCookieJson(json)
    expect(r.byPlatform.bilibili.matchedCount).toBe(1)
    expect(r.byPlatform.xiaohongshu.matchedCount).toBe(2)
    expect(r.byPlatform.youtube.matchedCount).toBe(1)
    expect(r.byPlatform.douyin.matchedCount).toBe(1)
    expect(r.byPlatform.kuaishou.matchedCount).toBe(1)
    expect(r.skippedCount).toBe(0)
    expect(summarizeCookieImport(r)).toContain('小红书 2 条')
  })

  it('缺少必填字段时给出缺失项', () => {
    const r = parseCookieJson(JSON.stringify([cookie('bili_jct', 'x', '.bilibili.com')]))
    expect(r.byPlatform.bilibili.missingRequired).toEqual(['SESSDATA'])
    expect(r.byPlatform.bilibili.matchedCount).toBe(1)
  })

  it('非法 JSON 与空输入给出明确中文错误', () => {
    expect(parseCookieJson('not json').error).toContain('不是有效的 JSON')
    expect(parseCookieJson('').error).toContain('请先粘贴')
    expect(parseCookieJson('{}').error).toContain('没有找到 Cookie 条目')
  })

  it('自动识别 JSON 开头，旧式文本不误判', () => {
    expect(looksLikeCookieJson('  [{"name":"a"}]')).toBe(true)
    expect(looksLikeCookieJson('{"cookies":[]}')).toBe(true)
    expect(looksLikeCookieJson('SESSDATA=xxx; bili_jct=yyy')).toBe(false)
  })

  it('同名 Cookie 去重，保留最后一条', () => {
    const r = parseCookieJson(JSON.stringify([
      cookie('SESSDATA', 'old', '.bilibili.com'),
      cookie('SESSDATA', 'new', '.bilibili.com'),
    ]))
    expect(pairsToCookieString(r.byPlatform.bilibili.pairs)).toBe('SESSDATA=new')
  })
})
