import { getTaskStatus } from '~/logic/api'
import { tasks, upsertTask } from '~/logic/storage'
import type { Ref } from 'vue'

let pollTimer: ReturnType<typeof setTimeout> | null = null

/**
 * 任务状态轮询 composable。
 * Popup 和 Sidepanel 共用同一套 poll 逻辑，避免三处重复。
 *
 * 用法：
 *   const { startPolling, stopPolling } = useTaskPolling(errorMsg)
 *   startPolling(taskId)  // 开始轮询
 *   stopPolling()         // 停止轮询（组件卸载或切换任务时调用）
 */
export function useTaskPolling(errorMsg: Ref<string>) {
  async function poll(taskId: string) {
    try {
      const res = await getTaskStatus(taskId)
      const cur = tasks.value?.find(t => t.taskId === taskId)
      if (cur) {
        upsertTask({
          ...cur,
          status: res.status,
          message: res.message,
          result: res.result ?? cur.result,
          updatedAt: Date.now(),
        })
      }
      if (res.status !== 'SUCCESS' && res.status !== 'FAILED')
        pollTimer = setTimeout(() => poll(taskId), 3000)
    }
    catch (e) {
      errorMsg.value = (e as Error).message
      pollTimer = setTimeout(() => poll(taskId), 5000)
    }
  }

  function startPolling(taskId: string) {
    stopPolling()
    poll(taskId)
  }

  function stopPolling() {
    if (pollTimer) {
      clearTimeout(pollTimer)
      pollTimer = null
    }
  }

  return { startPolling, stopPolling }
}
