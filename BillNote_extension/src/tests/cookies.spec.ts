import { describe, expect, it, vi } from 'vitest'

// cookies.ts -> api.ts -> storage.ts 会加载 webextension-polyfill，单测里用最小实现替代
vi.mock('webextension-polyfill', () => {
  const storage = {
    local: {
      get: vi.fn(async () => ({})),
      set: vi.fn(async () => undefined),
      remove: vi.fn(async () => undefined),
    },
    onChanged: { addListener: vi.fn(), removeListener: vi.fn() },
  }
  const cookies = { getAll: vi.fn(async () => []) }
  const runtime = { getURL: (p: string) => p }
  return { default: { storage, cookies, runtime }, storage, cookies, runtime }
})

describe('cookies', () => {
  it('只把小红书加进同步列表，小宇宙不需要 cookie', async () => {
    const { SUPPORTED_COOKIE_PLATFORMS } = await import('~/logic/cookies')
    expect(SUPPORTED_COOKIE_PLATFORMS).toContain('xiaohongshu')
    expect(SUPPORTED_COOKIE_PLATFORMS).not.toContain('xiaoyuzhou')
  })
})
