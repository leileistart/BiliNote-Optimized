import { create } from 'zustand'
import { persist, createJSONStorage } from 'zustand/middleware'
import { delete_task, generateNote } from '@/services/note.ts'
import { normalizeMediaType } from '@/constant/note.ts'
import { v4 as uuidv4 } from 'uuid'
import toast from 'react-hot-toast'
import { get, set, del } from 'idb-keyval'


export type TaskStatus =
  | 'PENDING'
  | 'RUNNING'
  // 后端真实返回的细分阶段
  | 'PARSING'
  | 'DOWNLOADING'
  | 'TRANSCRIBING'
  | 'SUMMARIZING'
  | 'SAVING'
  | 'SUCCESS'
  | 'FAILED'

/** 后端推送的实时日志事件（对应 backen app/services/note.py 的 events 数组） */
export interface TaskEvent {
  ts: string
  level: 'progress' | 'info' | 'success' | 'warning' | 'error'
  phase: string
  sub?: string | null
  code?: string | null
  message: string
}

export interface AudioMeta {
  cover_url: string
  duration: number
  file_path: string
  platform: string
  raw_info: any
  title: string
  video_id: string
}

export interface Segment {
  start: number
  end: number
  text: string
}

export interface Transcript {
  full_text: string
  language: string
  raw: any
  segments: Segment[]
}
export interface Markdown {
  ver_id: string
  content: string
  style: string
  /** 笔记类型 / 深度（P1）；旧版本只有 style */
  note_style_type?: string
  note_depth?: string
  model_name: string
  created_at: string
}

export interface Task {
  id: string
  markdown: string|Markdown [] //为了兼容之前的笔记
  transcript: Transcript
  status: TaskStatus
  audioMeta: AudioMeta
  createdAt: string
  platform: string
  /** 内容形态：video / images / audio（后端 media_type，缺省不展示标签） */
  mediaType?: string
  /** 阶段内子状态（如 SUBTITLE_TRYING / AUDIO_FETCHING），用于显示"现在在干嘛" */
  sub?: string | null
  /** 当前阶段进度 0-100（如 Whisper 转录百分比） */
  progress?: number | null
  /** 失败原因：错误码 + 中文三段文案（对应后端 TaskErrorCode） */
  code?: string | null
  errorTitle?: string | null
  errorDetail?: string | null
  errorSuggestion?: string | null
  /** 实时日志事件流 */
  events?: TaskEvent[]
  /** 流式输出：模型已经吐出来的笔记正文（在前端持续累积）。
   *  只活在内存里、不写本地存储（见下方 persist 的 partialize）——
   *  它每秒会更新十几次，持久化会把 IndexedDB 写爆。
   *  任务成功后由完整 markdown 取代。 */
  streamText?: string
  formData: {
    video_url: string
    link: undefined | boolean
    screenshot: undefined | boolean
    platform: string
    /** 内容形态（video / audio / images），小红书提交时为 null 由后端识别 */
    note_type?: string | null
    /** 笔记类型 / 深度（P1）；旧任务只有 style */
    note_style_type?: string
    note_depth?: string
    style?: string
    quality: string
    model_name: string
    provider_id: string
  }
}

interface TaskStore {
  tasks: Task[]
  currentTaskId: string | null
  addPendingTask: (taskId: string, platform: string, formData: any) => void
  updateTaskContent: (id: string, data: Partial<Omit<Task, 'id' | 'createdAt'>>) => void
  /** 追加一段流式文字（调用方已做节流，不要直接高频调用） */
  appendStreamText: (id: string, text: string) => void
  /** 清空流式文字（重试 / 任务重新开始时用） */
  clearStreamText: (id: string) => void
  removeTask: (id: string) => void
  clearTasks: () => void
  setCurrentTask: (taskId: string | null) => void
  getCurrentTask: () => Task | null
  retryTask: (id: string, payload?: any) => void
}

export const useTaskStore = create<TaskStore>()(
  persist(
    (set, get) => ({
      tasks: [],
      currentTaskId: null,

      addPendingTask: (taskId: string, platform: string, formData: any) =>

        set(state => ({
          tasks: [
            {
              formData: formData,
              id: taskId,
              status: 'PENDING',
              markdown: '',
              platform: platform,
              mediaType: normalizeMediaType(formData?.note_type),
              transcript: {
                full_text: '',
                language: '',
                raw: null,
                segments: [],
              },
              createdAt: new Date().toISOString(),
              audioMeta: {
                cover_url: '',
                duration: 0,
                file_path: '',
                platform: '',
                raw_info: null,
                title: '',
                video_id: '',
              },
            },
            ...state.tasks,
          ],
          currentTaskId: taskId, // 默认设置为当前任务
        })),

      updateTaskContent: (id, data) =>
          set(state => ({
            tasks: state.tasks.map(task => {
              if (task.id !== id) return task

              if (task.status === 'SUCCESS' && data.status === 'SUCCESS') return task

              // 如果是 markdown 字符串，封装为版本
              if (typeof data.markdown === 'string') {
                const prev = task.markdown
                const newVersion: Markdown = {
                  ver_id: `${task.id}-${uuidv4()}`,
                  content: data.markdown,
                  style: task.formData.style || '',
                  note_style_type: task.formData.note_style_type,
                  note_depth: task.formData.note_depth,
                  model_name: task.formData.model_name || '',
                  created_at: new Date().toISOString(),
                }

                let updatedMarkdown: Markdown[]
                if (Array.isArray(prev)) {
                  updatedMarkdown = [newVersion, ...prev]
                } else {
                  updatedMarkdown = [
                    newVersion,
                    ...(typeof prev === 'string' && prev
                        ? [{
                          ver_id: `${task.id}-${uuidv4()}`,
                          content: prev,
                          style: task.formData.style || '',
                          note_style_type: task.formData.note_style_type,
                          note_depth: task.formData.note_depth,
                          model_name: task.formData.model_name || '',
                          created_at: new Date().toISOString(),
                        }]
                        : []),
                  ]
                }

                return {
                  ...task,
                  ...data,
                  markdown: updatedMarkdown,
                }
              }

              return { ...task, ...data }
            }),
          })),


      appendStreamText: (id, text) =>
        set(state => ({
          tasks: state.tasks.map(task =>
            task.id === id ? { ...task, streamText: (task.streamText || '') + text } : task
          ),
        })),

      clearStreamText: id =>
        set(state => ({
          tasks: state.tasks.map(task =>
            task.id === id ? { ...task, streamText: '' } : task
          ),
        })),

      getCurrentTask: () => {
        const currentTaskId = get().currentTaskId
        return get().tasks.find(task => task.id === currentTaskId) || null
      },
      retryTask: async (id: string, payload?: any) => {

        if (!id){
          toast.error('任务不存在')
          return
        }
        const task = get().tasks.find(task => task.id === id)
        if (!task) return

        const newFormData = payload || task.formData
        try {
          await generateNote({
            ...newFormData,
            task_id: id,
          })
        } catch (e: any) {
          // 就绪门禁：转写模型未下载好。不要把任务标成 PENDING（会一直转），
          // 给提示让用户先去下载。
          if (e?.data?.reason === 'transcriber_model_not_ready') {
            toast.error(
              e?.data?.downloading
                ? '转写模型正在下载中，请稍候再重试'
                : '转写模型尚未下载，请先去「设置 → 音频转写配置」页下载',
            )
            return
          }
          console.error('重试任务失败：', e)
          return
        }

        set(state => ({
          tasks: state.tasks.map(t =>
              t.id === id
                  ? {
                    ...t,
                    formData: newFormData, // ✅ 显式更新 formData
                    status: 'PENDING',
                  }
                  : t
          ),
        }))
      },


      removeTask: async id => {
        const task = get().tasks.find(t => t.id === id)

        // 更新 Zustand 状态
        set(state => ({
          tasks: state.tasks.filter(task => task.id !== id),
          currentTaskId: state.currentTaskId === id ? null : state.currentTaskId,
        }))

        // 调用后端删除接口（如果找到了任务）
        if (task) {
          await delete_task({
            video_id: task.audioMeta.video_id,
            platform: task.platform,
          })
        }
      },

      clearTasks: () => set({ tasks: [], currentTaskId: null }),

      setCurrentTask: taskId => set({ currentTaskId: taskId }),
    }),
    {
      name: 'task-storage',
      // streamText 是每秒更新十几次的流式文字，必须排除出持久化，
      // 否则模型每吐一个字就要写一次 IndexedDB，会把浏览器存储拖垮。
      partialize: state => ({
        ...state,
        tasks: state.tasks.map(task => {
          const { streamText: _streamText, ...rest } = task
          return rest
        }),
      }),
      storage: createJSONStorage(() => ({
        getItem: async (name: string): Promise<string | null> => {
          const value = await get(name)
          return value ?? null
        },
        setItem: async (name: string, value: string): Promise<void> => {
          await set(name, value)
        },
        removeItem: async (name: string): Promise<void> => {
          await del(name)
        },
      })),
    }
  )
)
