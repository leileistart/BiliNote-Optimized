import { get, set, del } from 'idb-keyval'

import { get, set, del } from 'idb-keyval'

/**
 * 书童 Pageboy · 品牌与本地存储键。
 *
 * 品牌名统一为「书童 / Pageboy」。历史版本用过 bilinote 前缀的本地存储键，
 * 这里集中声明新键与旧键的映射，并提供一次性迁移：
 *   - 迁移只在旧键存在、新键不存在时发生，不会覆盖用户在新版本里写过的值；
 *   - 迁移后删除旧键，避免两套值长期并存。
 * 这样升级用户不会丢主题、默认模型、引导状态与布局比例。
 */

/** 品牌名：界面文案统一用这里的值，不要在组件里散写 */
export const BRAND = {
  /** 中文名 */
  name: '书童',
  /** 拉丁名（顶栏副标、窗口标题、发行名） */
  latin: 'Pageboy',
  /** 完整称呼，用于标题与关于页 */
  full: '书童 Pageboy',
} as const

/** localStorage 键（新）→ 旧键。顺序即迁移顺序。 */
const LEGACY_LOCAL_KEYS: Record<string, string> = {
  'pageboy-onboarded': 'bilinote-onboarded',
  'pageboy-theme': 'bilinote-theme',
  'pageboy-default-model': 'bilinote-default-model',
  'pageboy-home-layout': 'bilinote-home-layout',
  'pageboy:note-style-events': 'bilinote:note-style-events',
}

/** IndexedDB 键（新）→ 旧键。工作台缓存，丢了也能从服务端重新拉。 */
const LEGACY_IDB_KEYS: Record<string, string> = {
  'pageboy-wb:tasks:v1': 'bilinote-wb:tasks:v1',
  'pageboy-wb:documents:v1': 'bilinote-wb:documents:v1',
}

/** 前端用到的 localStorage 键，集中声明避免各处散写 */
export const STORAGE_KEYS = {
  onboarded: 'pageboy-onboarded',
  theme: 'pageboy-theme',
  defaultModel: 'pageboy-default-model',
  homeLayout: 'pageboy-home-layout',
  noteStyleEvents: 'pageboy:note-style-events',
  chat: 'pageboy-chat-storage',
} as const

/** 工作台 IndexedDB 缓存键 */
export const CACHE_KEYS = {
  tasks: 'pageboy-wb:tasks:v1',
  documents: 'pageboy-wb:documents:v1',
} as const

/** 自定义事件名：书童内部约定，带 pageboy: 前缀 */
export const EVENTS = {
  noteStyleSelected: 'pageboy:note-style-selected',
  showPreview: 'pageboy:show-preview',
} as const

let migrated = false

/**
 * 一次性迁移 localStorage 旧键。在应用入口（main.tsx）同步调用，
 * 早于任何读取存储的模块逻辑执行。
 */
export function migrateLegacyLocalStorage(): void {
  if (migrated || typeof window === 'undefined') return
  migrated = true
  try {
    for (const [next, legacy] of Object.entries(LEGACY_LOCAL_KEYS)) {
      const legacyValue = window.localStorage.getItem(legacy)
      if (legacyValue === null) continue
      if (window.localStorage.getItem(next) === null) {
        window.localStorage.setItem(next, legacyValue)
      }
      window.localStorage.removeItem(legacy)
    }
  }
  catch {
    /* localStorage 被禁用时忽略：迁移失败只是回到默认设置，不阻断启动 */
  }
}

/**
 * 一次性迁移 IndexedDB 旧键。异步，返回后旧键已删除。
 * 失败时静默：工作台缓存可从服务端重建。
 */
export async function migrateLegacyIdb(): Promise<void> {
  if (typeof window === 'undefined') return
  try {
    for (const [next, legacy] of Object.entries(LEGACY_IDB_KEYS)) {
      const legacyValue = await get(legacy)
      if (legacyValue === undefined) continue
      if ((await get(next)) === undefined) {
        await set(next, legacyValue)
      }
      await del(legacy)
    }
  }
  catch {
    /* 缓存迁移失败不阻断启动 */
  }
}
