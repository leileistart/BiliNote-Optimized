import { useEffect, useRef } from 'react'
import { useTaskStore } from '@/store/taskStore'
import { get_task_status } from '@/services/note.ts'
import { normalizeMediaType } from '@/constant/note.ts'
import toast from 'react-hot-toast'

// 连续轮询失败达到该次数才判定任务真正失败，避免瞬时网络抖动误杀任务
const MAX_CONSECUTIVE_FAILURES = 3

// 流式文字写入 store 的节流间隔（毫秒）。
// 模型吐字非常快（每秒几十次），收到一段就 set 一次会让 React 疯狂重渲染；
// 先在 ref 里攒着，每 150ms 统一写一次，看上去依旧是连续流出。
const STREAM_FLUSH_MS = 150

export const useTaskPolling = (interval = 1500) => {
  const tasks = useTaskStore(state => state.tasks)
  const updateTaskContent = useTaskStore(state => state.updateTaskContent)
  const appendStreamText = useTaskStore(state => state.appendStreamText)
  const removeTask = useTaskStore(state => state.removeTask)

  const tasksRef = useRef(tasks)
  // 记录每个任务连续轮询失败的次数，用于容错重试
  const failCountRef = useRef<Record<string, number>>({})
  // 流式文字缓冲：taskId -> 攒着还没写进 store 的文字
  const streamBufRef = useRef<Record<string, string>>({})
  // SSE 连接：taskId -> EventSource
  const sseRef = useRef<Record<string, EventSource>>({})

  // 每次 tasks 更新，把最新的 tasks 同步进去
  useEffect(() => {
    tasksRef.current = tasks
  }, [tasks])

  // 把缓冲区里的流式文字节流写入 store
  useEffect(() => {
    const timer = setInterval(() => {
      const buf = streamBufRef.current
      for (const id of Object.keys(buf)) {
        if (buf[id]) {
          appendStreamText(id, buf[id])
          buf[id] = ''
        }
      }
    }, STREAM_FLUSH_MS)
    return () => clearInterval(timer)
  }, [appendStreamText])

  // ---------- SSE：给进行中的任务建立实时流连接 ----------
  // 注意：轮询并没有被替换掉，它照常每 1.5 秒跑一次，负责状态/进度/错误/最终结果。
  // SSE 只额外负责"笔记正文的实时文字流"。所以万一 SSE 连不上或断掉，
  // 退化结果仅仅是"看不到文字往外冒"，进度展示一切照旧 —— 这就是降级路径。
  useEffect(() => {
    const activeIds = new Set(
      tasks.filter(t => t.status !== 'SUCCESS' && t.status !== 'FAILED').map(t => t.id)
    )

    // 任务已结束 → 关掉对应连接并清掉残留缓冲
    for (const id of Object.keys(sseRef.current)) {
      if (!activeIds.has(id)) {
        sseRef.current[id].close()
        delete sseRef.current[id]
        delete streamBufRef.current[id]
      }
    }

    // 新出现的任务 → 建立连接
    for (const id of activeIds) {
      if (sseRef.current[id]) continue

      const es = new EventSource(`/api/task_stream/${id}`)

      es.onmessage = ev => {
        try {
          const event = JSON.parse(ev.data)
          if (event.type === 'chunk') {
            const text = event.data?.text || ''
            if (text) {
              streamBufRef.current[id] = (streamBufRef.current[id] || '') + text
            }
          } else if (event.type === 'end' || event.type === 'error') {
            // 任务结束：关闭连接，最终结果交给轮询去拉
            es.close()
            delete sseRef.current[id]
          }
          // ping 心跳包：直接忽略，它的存在只是为了让连接不被掐断
        } catch (e) {
          console.warn('[SSE] 解析推送数据失败：', e)
        }
      }

      es.onerror = () => {
        // 出错就彻底关掉，阻止 EventSource 自动重连陷入死循环。
        // 轮询仍在跑，功能不受影响。
        es.close()
        delete sseRef.current[id]
      }

      sseRef.current[id] = es
    }
  }, [tasks])

  // 组件卸载：清理所有 SSE 连接，防止泄漏
  useEffect(() => {
    return () => {
      for (const es of Object.values(sseRef.current)) es.close()
      sseRef.current = {}
    }
  }, [])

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
          const {
            status,
            sub,
            progress,
            code,
            title,
            detail,
            suggestion,
            events,
            result,
            media_type,
          } = res

          if (!status) continue

          // 后端规范值为 video / images / audio；兼容旧值 image_text
          const incomingMediaType = normalizeMediaType(media_type ?? result?.media_type)

          const statusChanged = status !== task.status

          if (status === 'SUCCESS') {
            // 只在「第一次变成功」时写结果，避免重复创建 markdown 版本、重复弹 toast
            if (statusChanged) {
              const { markdown, transcript, audio_meta } = result || {}
              toast.success('笔记生成成功')
              updateTaskContent(task.id, {
                status,
                sub,
                progress,
                events,
                markdown,
                transcript,
                audioMeta: audio_meta,
                mediaType: incomingMediaType ?? task.mediaType,
              })
            }
            continue
          }

          if (status === 'FAILED') {
            if (statusChanged) {
              updateTaskContent(task.id, {
                status,
                sub,
                progress,
                events,
                code,
                errorTitle: title,
                errorDetail: detail,
                errorSuggestion: suggestion,
                mediaType: incomingMediaType ?? task.mediaType,
              })
              console.warn(`⚠️ 任务 ${task.id} 失败：${code || '未知'} ${title || ''}`)
            }
            continue
          }

          // 进行中：status 常常没变，但 sub / progress / events 一直在变。
          // 必须每次都写回 —— 否则用户永远看不到「字幕下载中 → 转录 37%」这类细颗粒进度。
          updateTaskContent(task.id, {
            status,
            sub,
            progress,
            events,
            mediaType: incomingMediaType ?? task.mediaType,
          })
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
