import { useEffect, useRef } from 'react'
import { useTaskStore } from '@/store/taskStore'
import { get_task_status } from '@/services/note.ts'
import toast from 'react-hot-toast'

// 连续轮询失败达到该次数才判定任务真正失败，避免瞬时网络抖动误杀任务
const MAX_CONSECUTIVE_FAILURES = 3

export const useTaskPolling = (interval = 3000) => {
  const tasks = useTaskStore(state => state.tasks)
  const updateTaskContent = useTaskStore(state => state.updateTaskContent)
  const removeTask = useTaskStore(state => state.removeTask)

  const tasksRef = useRef(tasks)
  // 记录每个任务连续轮询失败的次数，用于容错重试
  const failCountRef = useRef<Record<string, number>>({})

  // 每次 tasks 更新，把最新的 tasks 同步进去
  useEffect(() => {
    tasksRef.current = tasks
  }, [tasks])

  useEffect(() => {
    const timer = setInterval(async () => {
      const pendingTasks = tasksRef.current.filter(
        task => task.status != 'SUCCESS' && task.status != 'FAILED'
      )

      // 无活跃任务时跳过轮询
      if (pendingTasks.length === 0) return

      for (const task of pendingTasks) {
        try {
          const res = await get_task_status(task.id)
          // 成功拿到状态，重置连续失败计数
          failCountRef.current[task.id] = 0
          const { status } = res

          if (status && status !== task.status) {
            if (status === 'SUCCESS') {
              const { markdown, transcript, audio_meta } = res.result
              toast.success('笔记生成成功')
              updateTaskContent(task.id, {
                status,
                markdown,
                transcript,
                audioMeta: audio_meta,
              })
            } else if (status === 'FAILED') {
              updateTaskContent(task.id, { status })
              console.warn(`⚠️ 任务 ${task.id} 失败`)
            } else {
              updateTaskContent(task.id, { status })
            }
          }
        } catch (e) {
          const count = (failCountRef.current[task.id] ?? 0) + 1
          failCountRef.current[task.id] = count
          if (count >= MAX_CONSECUTIVE_FAILURES) {
            updateTaskContent(task.id, { status: 'FAILED' })
            console.error(`❌ 任务 ${task.id} 连续 ${count} 次轮询失败，标记为失败：`, e)
          } else {
            console.warn(
              `⚠️ 任务 ${task.id} 轮询失败（第 ${count}/${MAX_CONSECUTIVE_FAILURES} 次），下次自动重试：`,
              e
            )
          }
        }
      }
    }, interval)

    return () => clearInterval(timer)
  }, [interval])
}
