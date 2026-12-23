import { create } from 'zustand'
import { persist, createJSONStorage } from 'zustand/middleware'
import { delete_task, generateNote } from '@/services/note.ts'
import { normalizeMediaType } from '@/constant/note.ts'
import { v4 as uuidv4 } from 'uuid'
import toast from 'react-hot-toast'
import { get, set, del } from 'idb-keyval'
import type { VerbatimNote } from '@/types/workspace'
import { sanitizeVerbatimForStorage } from '@/lib/verbatim'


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
  // 服务重启 / 结果文件缺失导致的中断态（可重试）
  | 'INTERRUPTED'
  | 'CANCELLED'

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

/** 失败卡「已经保留了什么」：后端 /task_status 的 artifacts 字段。 */
export interface TaskArtifacts {
  audio: boolean
  transcript: boolean
  transcript_segments: number
  chapters: number
  draft: boolean
  result: boolean
}

/** 失败卡重试参数：主按钮用 CPU 复用中间产物，次按钮从头重来。 */
export interface RetryOptions {
  forceCpu?: boolean
  fresh?: boolean
  /** 表单页提交新参数时直接覆盖任务快照 */
  payload?: any
}

export interface RetryOutcome {
  ok: boolean
  /** 后端 409 / 本地防重：任务正在执行中 */
  busy?: boolean
  code?: number | string
  message?: string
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
  /** 进入终态（成功 / 失败 / 中断 / 取消）的时间：任务坞据此展示「刚完成」并自动沉底 */
  finishedAt?: string | null
  platform: string
  /** 内容形态：video / images / audio（后端 media_type，缺省不展示标签） */
  mediaType?: string
  /** 书面原文（第二份产出）；失败不阻断任务，可单独重试 */
  verbatim?: VerbatimNote | null
  /** 阶段内子状态（如 SUBTITLE_TRYING / AUDIO_FETCHING），用于显示"现在在干嘛" */
  sub?: string | null
  /** 当前阶段进度 0-100（如 Whisper 转录百分比） */
  progress?: number | null
  /** 最近一次有进展的时间（后端心跳），用于分阶段卡住检测 */
  lastProgressAt?: string | null
  /** 失败时实际卡住的阶段（后端 phase），如 DOWNLOADING / TRANSCRIBING */
  failedPhase?: string | null
  /** 已经产出的中间产物，失败卡展示「已经保留了什么」，重试时优先复用 */
  artifacts?: TaskArtifacts
  /** 轮询连续失败：状态未知、正在重连（不要直接标成 FAILED） */
  connectionLost?: boolean
  pollFailures?: number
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
  updateTaskContent: (id: string, data: Partial<Omit<Task, 'id' | 'createdAt'>>, options?: { force?: boolean }) => void
  /** 追加一段流式文字（调用方已做节流，不要直接高频调用） */
  appendStreamText: (id: string, text: string) => void
  /** 清空流式文字（重试 / 任务重新开始时用） */
  clearStreamText: (id: string) => void
  removeTask: (id: string) => void
  clearTasks: () => void
  setCurrentTask: (taskId: string | null) => void
  getCurrentTask: () => Task | null
  retryTask: (id: string, options?: RetryOptions) => Promise<RetryOutcome>
  /**
   * 用服务端任务列表对齐本地状态（单一状态源）。
   *
   * 本地 persist 只是缓存快照：任务状态以服务端 `/api/tasks` 为准。
   * - 服务端有这条 → 用服务端状态覆盖本地的 status / progress / sub / 错误字段；
   * - 服务端没有这条、而本地还认为它在跑 → 标成 INTERRUPTED（服务端已无此任务）。
   * markdown / transcript / streamText 等富字段仍留在本地，仅作展示缓存。
   */
  syncServerStatuses: (server: ServerTaskSnapshot[]) => void
}

/** 服务端任务列表里与「状态」有关的字段（由 workspaceStore 归一化后传入） */
export interface ServerTaskSnapshot {
  id: string
  status: string
  progress?: number | null
  sub?: string | null
  errorTitle?: string | null
  errorDetail?: string | null
  errorSuggestion?: string | null
}

const KNOWN_STATUSES = new Set<TaskStatus>([
  'PENDING', 'RUNNING', 'PARSING', 'DOWNLOADING', 'TRANSCRIBING',
  'SUMMARIZING', 'SAVING', 'SUCCESS', 'FAILED', 'INTERRUPTED', 'CANCELLED',
])

/** 同一任务的重试请求互斥：按钮连点 / 历史列表与失败卡同时点，只发一次。 */
const retryingTasks = new Set<string>()

const TERMINAL_STATUSES: TaskStatus[] = ['SUCCESS', 'FAILED', 'INTERRUPTED', 'CANCELLED']

const isTerminal = (status?: TaskStatus | null) =>
  Boolean(status && TERMINAL_STATUSES.includes(status))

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

      updateTaskContent: (id, data, options) =>
          set(state => ({
            tasks: state.tasks.map(task => {
              if (task.id !== id) return task

              // 成功后轮询不再重复写；但单独重跑书面原文需要 force 覆盖同一个成功任务
              if (task.status === 'SUCCESS' && data.status === 'SUCCESS' && !options?.force) return task

              // 第一次进入终态时记下时间：任务坞用它判断「刚完成」，避免把几小时前的旧任务也翻出来
              const finishedPatch =
                data.status && isTerminal(data.status) && task.status !== data.status
                  ? { finishedAt: new Date().toISOString() }
                  : {}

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
                  ...finishedPatch,
                  markdown: updatedMarkdown,
                }
              }

              return { ...task, ...data, ...finishedPatch }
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
      retryTask: async (id: string, options: RetryOptions = {}) => {
        if (!id) {
          toast.error('任务不存在')
          return { ok: false, message: '任务不存在' }
        }
        const task = get().tasks.find(task => task.id === id)
        if (!task) return { ok: false, message: '任务不存在' }

        // 本地防重：同一任务的上一次重试还在路上，直接忽略这次点击
        if (retryingTasks.has(id)) {
          return { ok: false, busy: true, message: '任务正在执行中，请稍候' }
        }
        retryingTasks.add(id)

        const newFormData = options.payload || task.formData
        try {
          await generateNote({
            ...newFormData,
            task_id: id,
            force_cpu: Boolean(options.forceCpu),
            fresh: Boolean(options.fresh),
          })
        } catch (e: any) {
          const code = e?.code ?? e?.status ?? e?.response?.status
          // 后端 409：任务已在执行，属于正常并发保护，不该弹红色报错
          if (Number(code) === 409) {
            toast('任务正在执行中，请稍候', { icon: '⏳' })
            const backendStatus = e?.data?.status
            if (backendStatus) {
              set(state => ({
                tasks: state.tasks.map(t =>
                  t.id === id && t.status !== backendStatus
                    ? { ...t, status: backendStatus, connectionLost: false }
                    : t
                ),
              }))
            }
            return { ok: false, busy: true, code: 409, message: e?.msg || '任务正在执行中，请稍候' }
          }
          // 就绪门禁：转写模型未下载好。不要把任务标成 PENDING（会一直转），
          // 给提示让用户先去下载。
          if (e?.data?.reason === 'transcriber_model_not_ready') {
            toast.error(
              e?.data?.downloading
                ? '转写模型正在下载中，请稍候再重试'
                : '转写模型尚未下载，请先去「设置 → 音频转写配置」页下载',
            )
            return { ok: false, code, message: e?.msg || '转写模型尚未就绪' }
          }
          console.error('重试任务失败：', e)
          toast.error(e?.msg || '重试失败，请稍后再试')
          return { ok: false, code, message: e?.msg || '重试失败' }
        } finally {
          retryingTasks.delete(id)
        }

        set(state => ({
          tasks: state.tasks.map(t =>
            t.id === id
              ? {
                  ...t,
                  formData: newFormData, // ✅ 显式更新 formData
                  status: 'PENDING',
                  progress: null,
                  sub: null,
                  // 重新开始后旧错误 / 重连 / 卡住提示都失效；产物保留（本次会复用）
                  code: null,
                  errorTitle: null,
                  errorDetail: null,
                  errorSuggestion: null,
                  failedPhase: null,
                  connectionLost: false,
                  pollFailures: 0,
                  streamText: '',
                  finishedAt: null,
                }
              : t
          ),
        }))
        return { ok: true }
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

      syncServerStatuses: server => {
        if (!Array.isArray(server) || server.length === 0) return
        const byId = new Map(server.map(item => [item.id, item]))
        set(state => ({
          tasks: state.tasks.map(task => {
            const snapshot = byId.get(task.id)
            // 列表是分页 / 可筛选的，「不在这一页」不等于「服务端已删除」，
            // 所以缺席的任务一律不动，交给逐条轮询（/task_status）去对齐。
            if (!snapshot) return task

            const nextStatus = String(snapshot.status || '').toUpperCase() as TaskStatus
            if (!KNOWN_STATUSES.has(nextStatus)) return task

            // 已经成功且服务端也说成功：不要重复写，避免再造一个 markdown 版本
            if (task.status === 'SUCCESS' && nextStatus === 'SUCCESS') return task
            if (task.status === nextStatus) return task

            const finishedPatch =
              isTerminal(nextStatus) && task.status !== nextStatus
                ? { finishedAt: new Date().toISOString() }
                : {}

            return {
              ...task,
              status: nextStatus,
              // 列表接口未必带这些细粒度字段，缺了就保留轮询写进来的值
              progress: snapshot.progress ?? task.progress ?? null,
              sub: snapshot.sub ?? task.sub ?? null,
              errorTitle: snapshot.errorTitle ?? task.errorTitle ?? null,
              errorDetail: snapshot.errorDetail ?? task.errorDetail ?? null,
              errorSuggestion: snapshot.errorSuggestion ?? task.errorSuggestion ?? null,
              // 服务端有权威状态：本地「状态未知 / 正在重连」的提示可以撤掉
              connectionLost: false,
              pollFailures: 0,
              ...finishedPatch,
            }
          }),
        }))
      },
    }),
    {
      name: 'task-storage',
      // streamText 是每秒更新十几次的流式文字，必须排除出持久化，
      // 否则模型每吐一个字就要写一次 IndexedDB，会把浏览器存储拖垮。
      partialize: state => ({
        ...state,
        tasks: state.tasks.map(task => {
          const { streamText: _streamText, ...rest } = task
          // 超过 20 万字符的书面原文不写本地存储：只留 file 路径，
          // 避免长视频把 IndexedDB 撑大（内存里的任务仍能正常展示）。
          return { ...rest, verbatim: sanitizeVerbatimForStorage(task.verbatim) }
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
