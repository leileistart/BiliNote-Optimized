import { useWebExtensionStorage } from '~/composables/useWebExtensionStorage'
import type { Settings, TaskRecord } from './types'
import {
  DEFAULT_SETTINGS,
  LEGACY_SETTINGS_KEY,
  LEGACY_TASKS_KEY,
  MAX_TASKS,
  SETTINGS_KEY,
  TASKS_KEY,
} from './constants'

export { DEFAULT_BACKEND_URL, DEFAULT_SETTINGS, MAX_TASKS } from './constants'

// 全局共享设置（popup / options / sidepanel 三个 Vue 上下文都读这一份）
// 注意：background service worker 不要 import 这个文件，改用 chrome.storage 直读

/**
 * 品牌改名前的旧键迁移：只在「新键还没有、旧键存在」时搬一次，搬完删旧键。
 * 不覆盖用户在新版本里已经改过的值。
 */
async function migrateLegacyKey(nextKey: string, legacyKey: string): Promise<void> {
  try {
    const storage = (globalThis as any).browser?.storage?.local
      ?? (globalThis as any).chrome?.storage?.local
    if (!storage)
      return
    const obj = await storage.get([nextKey, legacyKey])
    const legacy = obj?.[legacyKey]
    if (legacy == null || obj?.[nextKey] != null)
      return
    await storage.set({ [nextKey]: legacy })
    await storage.remove(legacyKey)
  }
  catch {
    // 迁移失败只是回到默认设置，不阻断插件启动
  }
}

// 顶层 await 在 es2016 目标下不稳妥：改成不阻塞的异步调用，
// 迁移完成前最多读到默认值，随后 storage 变更监听会把搬好的值同步进来。
void migrateLegacyKey(SETTINGS_KEY, LEGACY_SETTINGS_KEY)
void migrateLegacyKey(TASKS_KEY, LEGACY_TASKS_KEY)
export const { data: settings, dataReady: settingsReady } = useWebExtensionStorage<Settings>(
  SETTINGS_KEY,
  DEFAULT_SETTINGS,
  { mergeDefaults: true },
)

export const { data: tasks, dataReady: tasksReady } = useWebExtensionStorage<TaskRecord[]>(
  TASKS_KEY,
  [],
)

export function upsertTask(record: TaskRecord) {
  const list = tasks.value ?? []
  const idx = list.findIndex(t => t.taskId === record.taskId)
  if (idx >= 0)
    list.splice(idx, 1, { ...list[idx], ...record })
  else
    list.unshift(record)
  tasks.value = list.slice(0, MAX_TASKS)
}

export function removeTask(taskId: string) {
  const list = tasks.value ?? []
  tasks.value = list.filter(t => t.taskId !== taskId)
}
