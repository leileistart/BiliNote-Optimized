import { useEffect } from 'react'
import { useWorkspaceStore } from '@/store/workspaceStore'

/** 应用启动时从服务端拉取工作台数据（缓存先展示，服务端结果覆盖）。 */
export const useWorkspaceBootstrap = (enabled = true) => {
  const bootstrap = useWorkspaceStore(state => state.bootstrap)
  useEffect(() => {
    if (!enabled) return
    bootstrap()
  }, [bootstrap, enabled])
}

/** 有活跃任务时轮询 batch_status，驱动收件箱/队列的阶段与进度展示。 */
export const useWorkspacePolling = (interval = 3000, enabled = true) => {
  const refreshActiveTasks = useWorkspaceStore(state => state.refreshActiveTasks)
  useEffect(() => {
    if (!enabled) return
    const tick = () => {
      if (document.visibilityState === 'visible') {
        refreshActiveTasks()
      }
    }
    tick()
    const timer = setInterval(tick, interval)
    return () => clearInterval(timer)
  }, [enabled, interval, refreshActiveTasks])
}
