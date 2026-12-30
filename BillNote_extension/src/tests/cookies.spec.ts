import { beforeEach, describe, expect, it, vi } from 'vitest'

const { getAll, setDownloaderCookie } = vi.hoisted(() => ({
  getAll: vi.fn(),
  setDownloaderCookie: vi.fn(async () => undefined),
}))

vi.mock('webextension-polyfill', () => {
  const storage = {
    local: {
      get: vi.fn(async () => ({})),
      set: vi.fn(async () => undefined),
      remove: vi.fn(async () => undefined),
    },
    onChanged: { addListener: vi.fn(), removeListener: vi.fn() },
  }
  const runtime = { getURL: (p: string) => p }
  // AutoImport 会把 `browser` 作为具名导入注入到 logic/cookies.ts，mock 必须同时导出 browser
  const browser = { cookies: { getAll }, storage, runtime }
  return { default: browser, browser, storage, runtime }
})

vi.mock('~/logic/api', () => ({ setDownloaderCookie }))

beforeEach(() => {
  getAll.mockReset()
  setDownloaderCookie.mockClear()
  vi.stubGlobal('browser', { cookies: { getAll } })
})

describe('cookies', () => {
  it('只把有登录态需求的平台加进同步列表，小宇宙不需要 cookie', async () => {
    const { SUPPORTED_COOKIE_PLATFORMS } = await import('~/logic/cookies')
    expect(SUPPORTED_COOKIE_PLATFORMS).toContain('xiaohongshu')
    expect(SUPPORTED_COOKIE_PLATFORMS).not.toContain('xiaoyuzhou')
  })

  it('只按白名单读取必要字段，不整域打包', async () => {
    getAll.mockResolvedValue([
      { name: 'SESSDATA', value: 's', domain: '.bilibili.com' },
      { name: 'bili_jct', value: 'j', domain: '.bilibili.com' },
      { name: 'buvid3', value: 'ignore', domain: '.bilibili.com' },
      { name: '_ga', value: 'tracker', domain: '.google-analytics.com' },
    ])
    const { readBrowserCookies } = await import('~/logic/cookies')
    const res = await readBrowserCookies('bilibili')
    expect(res.pairs).toEqual(['SESSDATA=s', 'bili_jct=j'])
    expect(res.missingRequired).toEqual([])
  })

  it('缺必填字段或没有登录态时返回失败，且不覆盖后端已有配置', async () => {
    getAll.mockResolvedValue([{ name: 'bili_jct', value: 'j', domain: '.bilibili.com' }])
    const { syncCookieToBackend } = await import('~/logic/cookies')
    const res = await syncCookieToBackend('bilibili')
    expect(res.ok).toBe(false)
    expect(res.missingRequired).toEqual(['SESSDATA'])
    expect(res.error).toContain('缺少 SESSDATA')
    expect(setDownloaderCookie).not.toHaveBeenCalled()

    getAll.mockResolvedValue([])
    const empty = await syncCookieToBackend('youtube')
    expect(empty.ok).toBe(false)
    expect(setDownloaderCookie).not.toHaveBeenCalled()
  })

  it('白名单齐全时只写入白名单字段', async () => {
    getAll.mockResolvedValue([
      { name: 'SESSDATA', value: 's', domain: '.bilibili.com' },
      { name: 'DedeUserID', value: '123', domain: '.bilibili.com' },
      { name: 'other', value: 'x', domain: '.bilibili.com' },
    ])
    const { syncCookieToBackend } = await import('~/logic/cookies')
    const res = await syncCookieToBackend('bilibili')
    expect(res.ok).toBe(true)
    expect(res.count).toBe(2)
    expect(setDownloaderCookie).toHaveBeenCalledWith('bilibili', 'SESSDATA=s; DedeUserID=123')
  })

  it('YouTube 兼容 google.com 域下的 SID 等字段', async () => {
    getAll.mockImplementation(async ({ domain }: { domain: string }) =>
      domain === 'google.com'
        ? [{ name: 'SID', value: 'sid', domain: '.google.com' }]
        : [],
    )
    const { readBrowserCookies } = await import('~/logic/cookies')
    const res = await readBrowserCookies('youtube')
    expect(res.pairs).toEqual(['SID=sid'])
  })
})
