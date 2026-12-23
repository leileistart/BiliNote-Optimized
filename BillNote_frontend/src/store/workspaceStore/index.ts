import { create } from 'zustand'
import { get as idbGet, set as idbSet } from 'idb-keyval'
import toast from 'react-hot-toast'
import { workspaceApi, isUnsupportedError } from '@/services/workspace'
import { generateNote } from '@/services/note'
import type { TranscribeOptionsValue } from '@/components/TranscribeOptions'
import { useModelStore } from '@/store/modelStore'
import { useTaskStore } from '@/store/taskStore'
import {
  extractPage,
  filterDocumentsLocally,
  filterTasksLocally,
  isActiveGroup,
  legacyTaskToDocument,
  legacyTaskToWorkspaceTask,
  normalizeDocument,
  normalizeTask,
  rangeToDates,
} from '@/lib/workspace'
import type {
  DocumentListQuery,
  TaskListQuery,
  WorkspaceDocument,
  WorkspaceTask,
} from '@/types/workspace'
import { CACHE_KEYS as BRAND_CACHE_KEYS, STORAGE_KEYS, migrateLegacyIdb } from '@/lib/brand'

const CACHE_KEYS = BRAND_CACHE_KEYS

/** 笔记库请求序号：丢弃迟到的旧响应，避免筛选态被上一个条件的返回覆盖 */
let documentsRequestId = 0

const DEFAULT_MODEL_KEY = STORAGE_KEYS.defaultModel

const DEFAULT_TASK_QUERY: TaskListQuery = { page: 1, pageSize: 50 }
const DEFAULT_DOCUMENT_QUERY: DocumentListQuery = { page: 1, pageSize: 12, range: 'all' }

/** 有任意服务端筛选条件时，不再把旧版本地缓存混进当前页（本地数据无法参与服务端筛选与计数） */
const hasDocumentFilters = (query: DocumentListQuery) =>
  Boolean(
    query.keyword?.trim() ||
      query.platform ||
      query.favorite !== undefined ||
      query.noteStyleType ||
      query.noteDepth ||
      (query.range && query.range !== 'all'),
  )

const UNSUPPORTED_MESSAGE = '工作台接口未就绪（/api/tasks 返回 404），当前展示本地缓存与旧版历史记录'

interface CachedPage<T> {
  items: T[]
  total: number
  savedAt: string
}

const mergeById = <T extends { id: string }>(server: T[], local: T[]): T[] => {
  const ids = new Set(server.map(item => item.id))
  return [...server, ...local.filter(item => !ids.has(item.id))]
}

const normalizeBatchResult = (raw: any): WorkspaceTask[] => {
  if (!raw) return []
  if (Array.isArray(raw)) {
    return raw.map(normalizeTask).filter((v): v is WorkspaceTask => Boolean(v))
  }
  const container = raw.items ?? raw.tasks ?? raw.statuses ?? raw.results
  if (Array.isArray(container)) {
    return container.map(normalizeTask).filter((v): v is WorkspaceTask => Boolean(v))
  }
  if (typeof raw === 'object') {
    return Object.entries(raw)
      .map(([id, value]) => normalizeTask({ id, ...(value as Record<string, any>) }))
      .filter((v): v is WorkspaceTask => Boolean(v))
  }
  return []
}

/** 读取旧版 zustand persist（task-storage）里的本地历史，不丢弃任何一条。 */
const readLegacyHistory = async (): Promise<{ tasks: WorkspaceTask[]; documents: WorkspaceDocument[] }> => {
  try {
    const stored = await idbGet('task-storage')
    if (!stored) return { tasks: [], documents: [] }
    const parsed = typeof stored === 'string' ? JSON.parse(stored) : stored
    const legacyTasks: any[] = parsed?.state?.tasks ?? []
    const tasks = legacyTasks
      .map(legacyTaskToWorkspaceTask)
      .filter((v): v is WorkspaceTask => Boolean(v))
    const documents = legacyTasks
      .map(legacyTaskToDocument)
      .filter((v): v is WorkspaceDocument => Boolean(v))
    return { tasks, documents }
  } catch (error) {
    console.warn('[workspace] 读取旧版本地历史失败：', error)
    return { tasks: [], documents: [] }
  }
}

interface WorkspaceState {
  tasks: WorkspaceTask[]
  serverTasks: WorkspaceTask[]
  localTasks: WorkspaceTask[]
  tasksTotal: number
  tasksLoading: boolean
  taskError: string | null
  taskQuery: TaskListQuery

  documents: WorkspaceDocument[]
  serverDocuments: WorkspaceDocument[]
  localDocuments: WorkspaceDocument[]
  documentsTotal: number
  documentsLoading: boolean
  documentError: string | null
  documentQuery: DocumentListQuery

  /** null = 尚未探测；false = 后端工作台接口未合并 */
  serverAvailable: boolean | null
  hydrated: boolean
  bootstrapping: boolean
  lastSyncedAt: string | null

  bootstrap: () => Promise<void>
  refreshTasks: (patch?: Partial<TaskListQuery>) => Promise<void>
  refreshDocuments: (patch?: Partial<DocumentListQuery>) => Promise<void>
  refreshActiveTasks: () => Promise<void>
  submitToInbox: (payload: {
    videoUrl: string
    platform: string
    transcribe?: TranscribeOptionsValue
    /**
     * 读法（生成页抽屉）：留空的项走默认值。
     * 默认值与 handoff 一致：通用笔记 / 标准深度 / 目录 + 要点总结 / 均衡下载质量 / 视频理解关闭。
     */
    note?: {
      modelName?: string
      providerId?: string
      noteStyleType?: string
      noteDepth?: string
      format?: string[]
      quality?: string
      videoUnderstanding?: boolean
      videoInterval?: number
      gridSize?: [number, number]
      extras?: string
      noteType?: string | null
    }
  }) => Promise<string>
  cancelTask: (taskId: string) => Promise<void>
  retryTask: (taskId: string) => Promise<void>
  removeTask: (taskId: string) => Promise<void>
  toggleFavorite: (documentId: string) => Promise<void>
  removeDocument: (documentId: string) => Promise<void>
  getDocumentById: (documentId: string) => Promise<WorkspaceDocument | null>
  setTaskQuery: (patch: Partial<TaskListQuery>) => void
  setDocumentQuery: (patch: Partial<DocumentListQuery>) => void
}

export const useWorkspaceStore = create<WorkspaceState>()((set, get) => ({
  tasks: [],
  serverTasks: [],
  localTasks: [],
  tasksTotal: 0,
  tasksLoading: false,
  taskError: null,
  taskQuery: DEFAULT_TASK_QUERY,

  documents: [],
  serverDocuments: [],
  localDocuments: [],
  documentsTotal: 0,
  documentsLoading: false,
  documentError: null,
  documentQuery: DEFAULT_DOCUMENT_QUERY,

  serverAvailable: null,
  hydrated: false,
  bootstrapping: false,
  lastSyncedAt: null,

  bootstrap: async () => {
    if (get().bootstrapping || get().hydrated) return
    set({ bootstrapping: true })

    // 0) 品牌改名前的旧 IndexedDB 缓存键先迁过来，升级用户首屏不空
    await migrateLegacyIdb()

    // 1) 先展示 IndexedDB 缓存，避免白屏
    try {
      const [cachedTasks, cachedDocuments] = await Promise.all([
        idbGet(CACHE_KEYS.tasks) as Promise<CachedPage<WorkspaceTask> | undefined>,
        idbGet(CACHE_KEYS.documents) as Promise<CachedPage<WorkspaceDocument> | undefined>,
      ])
      if (cachedTasks?.items?.length) {
        set({
          tasks: cachedTasks.items,
          serverTasks: cachedTasks.items,
          tasksTotal: cachedTasks.total ?? cachedTasks.items.length,
        })
      }
      if (cachedDocuments?.items?.length) {
        set({
          documents: cachedDocuments.items,
          serverDocuments: cachedDocuments.items,
          documentsTotal: cachedDocuments.total ?? cachedDocuments.items.length,
        })
      }
    } catch (error) {
      console.warn('[workspace] 读取缓存失败：', error)
    }

    // 2) 兼容旧版本地历史：只作为「服务端不可用时的缓存快照」备用，
    //    服务端可用时不再混进列表（否则服务端已删的任务会一直阴魂不散）。
    const legacy = await readLegacyHistory()
    set({
      localTasks: legacy.tasks,
      localDocuments: legacy.documents,
    })

    // 3) 以服务端为准拉取首页
    await Promise.all([get().refreshTasks({ page: 1 }), get().refreshDocuments({ page: 1 })])
    set({ hydrated: true, bootstrapping: false })
  },

  refreshTasks: async patch => {
    const query = { ...get().taskQuery, ...patch }
    set({ taskQuery: query, tasksLoading: true, taskError: null })
    try {
      const raw = await workspaceApi.listTasks(query)
      const page = extractPage(raw, normalizeTask, query.page, query.pageSize)
      set(() => {
        // 单一状态源：服务端可用时列表只认服务端数据，不混入旧版本地历史
        return {
          serverTasks: page.items,
          tasks: page.items,
          tasksTotal: page.total,
          serverAvailable: true,
          tasksLoading: false,
          lastSyncedAt: new Date().toISOString(),
        }
      })
      // 把权威状态推给生成页 / 任务坞用的 taskStore，本地 persist 退化为缓存快照
      useTaskStore.getState().syncServerStatuses(
        page.items.map(task => ({
          id: task.id,
          status: task.status,
          progress: task.progress,
          sub: task.sub,
          errorTitle: task.errorTitle,
          errorDetail: task.errorDetail,
          errorSuggestion: task.errorSuggestion,
        })),
      )
      idbSet(CACHE_KEYS.tasks, {
        items: page.items,
        total: page.total,
        savedAt: new Date().toISOString(),
      } satisfies CachedPage<WorkspaceTask>).catch(() => undefined)
    } catch (error) {
      const unsupported = isUnsupportedError(error)
      const message = unsupported ? UNSUPPORTED_MESSAGE : (error as Error)?.message || '任务列表加载失败'
      set(state => {
        if (!unsupported) {
          return { tasksLoading: false, taskError: message }
        }
        // 接口未合并：保留 IndexedDB 缓存 + 旧版本地历史，并做客户端筛选/分页
        const filtered = filterTasksLocally(mergeById(state.serverTasks, state.localTasks), query)
        const start = (query.page - 1) * query.pageSize
        return {
          tasksLoading: false,
          taskError: message,
          serverAvailable: false,
          tasks: filtered.slice(start, start + query.pageSize),
          tasksTotal: filtered.length,
        }
      })
    }
  },

  refreshDocuments: async patch => {
    const query = { ...get().documentQuery, ...patch }
    // 快速切换筛选时可能有多个请求在飞，只让最后一次的结果落地，避免旧响应覆盖新结果
    const requestId = ++documentsRequestId
    set({ documentQuery: query, documentsLoading: true, documentError: null })
    const { startDate, endDate } = rangeToDates(query.range)
    try {
      const raw = await workspaceApi.listDocuments(query, startDate, endDate)
      if (requestId !== documentsRequestId) return
      const page = extractPage(raw, normalizeDocument, query.page, query.pageSize)
      set(state => {
        const mergeLocal = query.page === 1 && !hasDocumentFilters(query)
        const merged = mergeLocal ? mergeById(page.items, state.localDocuments) : page.items
        return {
          serverDocuments: page.items,
          documents: merged,
          documentsTotal: mergeLocal
            ? page.total + (merged.length - page.items.length)
            : page.total,
          serverAvailable: true,
          documentsLoading: false,
          lastSyncedAt: new Date().toISOString(),
        }
      })
      idbSet(CACHE_KEYS.documents, {
        items: page.items,
        total: page.total,
        savedAt: new Date().toISOString(),
      } satisfies CachedPage<WorkspaceDocument>).catch(() => undefined)
    } catch (error) {
      if (requestId !== documentsRequestId) return
      const unsupported = isUnsupportedError(error)
      const message = unsupported ? UNSUPPORTED_MESSAGE : (error as Error)?.message || '笔记库加载失败'
      set(state => {
        if (!unsupported) {
          return { documentsLoading: false, documentError: message }
        }
        const filtered = filterDocumentsLocally(
          mergeById(state.serverDocuments, state.localDocuments),
          query,
        )
        const start = (query.page - 1) * query.pageSize
        return {
          documentsLoading: false,
          documentError: message,
          serverAvailable: false,
          documents: filtered.slice(start, start + query.pageSize),
          documentsTotal: filtered.length,
        }
      })
    }
  },

  refreshActiveTasks: async () => {
    const active = get().tasks.filter(task => task.source === 'server' && isActiveGroup(task.group))
    if (active.length === 0) return

    const apply = (updates: WorkspaceTask[]) => {
      if (updates.length === 0) return
      const map = new Map(updates.map(task => [task.id, task]))
      const finishedIds: string[] = []
      set(state => {
        const nextTasks = state.tasks.map(task => {
          const update = map.get(task.id)
          if (!update) return task
          if (isActiveGroup(task.group) && update.group === 'success') finishedIds.push(task.id)
          return { ...task, ...update }
        })
        const nextServer = state.serverTasks.map(task => {
          const update = map.get(task.id)
          return update ? { ...task, ...update } : task
        })
        return { tasks: nextTasks, serverTasks: nextServer, lastSyncedAt: new Date().toISOString() }
      })
      if (finishedIds.length > 0) {
        get().refreshDocuments({ page: 1 })
      }
    }

    try {
      const raw = await workspaceApi.batchTaskStatus(active.map(task => task.id))
      apply(normalizeBatchResult(raw))
    } catch (error) {
      if (isUnsupportedError(error)) return
      // 批量接口失败时退回逐条查询，最多 10 条，避免请求风暴
      for (const task of active.slice(0, 10)) {
        try {
          const raw = await workspaceApi.getTask(task.id)
          const normalized = normalizeTask(raw)
          if (normalized) apply([normalized])
        } catch {
          /* 单条失败忽略，下一轮继续 */
        }
      }
    }
  },

  submitToInbox: async ({ videoUrl, platform, transcribe, note }) => {
    if (useModelStore.getState().modelList.length === 0) {
      await useModelStore.getState().loadEnabledModels()
    }
    const model = resolveDefaultModel()
    if (!model && !note?.modelName) {
      throw new Error('还没有可用的模型，请先到「设置 → 模型供应商」添加')
    }
    const result: any = await generateNote({
      video_url: videoUrl,
      platform,
      quality: note?.quality || 'medium',
      model_name: note?.modelName || model!.model_name,
      provider_id: note?.providerId || model!.provider_id,
      note_style_type: note?.noteStyleType || 'general',
      // 深度缺省按「标准」：与 handoff 拍板一致，不再由质量档悄悄改写
      note_depth: note?.noteDepth || 'standard',
      format: note?.format ?? ['toc', 'summary'],
      grid_size: note?.gridSize ?? [],
      video_understand: note?.videoUnderstanding ?? false,
      video_interval: note?.videoInterval,
      extras: note?.extras || undefined,
      note_type: note?.noteType,
      // 与生成页同一套字段：空字符串 / auto 由后端按全局配置处理
      transcriber_type: transcribe?.transcriber_type || undefined,
      whisper_model_size: transcribe?.whisper_model_size || undefined,
      whisper_device: transcribe?.whisper_device || 'auto',
      language: transcribe?.language || 'auto',
    })
    const taskId = result?.task_id
    if (!taskId) throw new Error('后端未返回任务 id，请稍后重试')

    const optimistic: WorkspaceTask = {
      id: taskId,
      title: '新任务（等待解析）',
      platform,
      status: 'PENDING',
      group: 'queued',
      stage: '等待开始',
      progress: null,
      createdAt: new Date().toISOString(),
      source: 'server',
    }
    set(state => ({
      // 乐观条目只进当前列表等服务端确认，不写进 localTasks ——
      // localTasks 是「旧版本地历史」的缓存快照，不能被新提交污染
      tasks: [optimistic, ...state.tasks.filter(task => task.id !== taskId)],
      tasksTotal: state.tasksTotal + 1,
    }))
    return taskId
  },

  cancelTask: async taskId => {
    const task = get().tasks.find(item => item.id === taskId)
    if (task?.source === 'local') {
      toast.error('旧版本地历史任务无法取消，请回到「生成」重新提交')
      return
    }
    try {
      await workspaceApi.cancelTask(taskId)
    } catch (error) {
      if (isUnsupportedError(error)) {
        toast.error('后端暂不支持取消任务')
        return
      }
      toast.error((error as Error)?.message || '取消失败')
      return
    }
    set(state => ({
      tasks: state.tasks.map(item =>
        item.id === taskId
          ? { ...item, status: 'CANCELED', group: 'canceled', stage: '已取消' }
          : item,
      ),
    }))
    toast.success('已提交取消')
  },

  retryTask: async taskId => {
    const task = get().tasks.find(item => item.id === taskId)
    try {
      if (task?.source === 'local') {
        await useTaskStore.getState().retryTask(taskId)
      } else {
        await workspaceApi.retryTask(taskId)
      }
    } catch (error) {
      if (!isUnsupportedError(error)) {
        toast.error((error as Error)?.message || '重试失败')
        return
      }
      // 后端重试接口未合并：用旧 generate_note 接口带 task_id 重跑
      if (task?.source === 'local') {
        await useTaskStore.getState().retryTask(taskId)
      } else if (task?.formData?.model_name && task?.formData?.provider_id) {
        try {
          await generateNote({ ...task.formData, task_id: taskId } as any)
        } catch {
          return
        }
      } else {
        toast.error('后端暂不支持重试，且本地没有该任务的生成参数')
        return
      }
    }
    set(state => ({
      tasks: state.tasks.map(item =>
        item.id === taskId
          ? { ...item, status: 'PENDING', group: 'queued', stage: '等待开始', progress: null }
          : item,
      ),
    }))
    toast.success('已重新加入队列')
  },

  removeTask: async taskId => {
    const task = get().tasks.find(item => item.id === taskId)
    try {
      await workspaceApi.deleteTask(taskId)
    } catch (error) {
      if (!isUnsupportedError(error)) {
        toast.error((error as Error)?.message || '删除失败')
        return
      }
      if (task?.source === 'local') {
        try {
          await useTaskStore.getState().removeTask(taskId)
        } catch {
          /* 旧接口删除失败不阻塞本地列表移除 */
        }
      }
    }
    set(state => ({
      tasks: state.tasks.filter(item => item.id !== taskId),
      serverTasks: state.serverTasks.filter(item => item.id !== taskId),
      localTasks: state.localTasks.filter(item => item.id !== taskId),
      tasksTotal: Math.max(0, state.tasksTotal - 1),
    }))
    toast.success('任务已删除')
  },

  toggleFavorite: async documentId => {
    const doc = get().documents.find(item => item.id === documentId)
    if (!doc) return
    if (doc.source === 'local') {
      toast.error('旧版本地缓存笔记暂不支持收藏，待后端同步后即可使用')
      return
    }
    const nextFavorite = !doc.favorite
    const patchFavorite = (items: WorkspaceDocument[]) =>
      items.map(item => (item.id === documentId ? { ...item, favorite: nextFavorite } : item))
    set(state => ({
      documents: patchFavorite(state.documents),
      serverDocuments: patchFavorite(state.serverDocuments),
    }))
    try {
      await workspaceApi.updateDocument(documentId, { favorite: nextFavorite })
    } catch (error) {
      // 回滚
      set(state => ({
        documents: state.documents.map(item =>
          item.id === documentId ? { ...item, favorite: doc.favorite } : item,
        ),
        serverDocuments: state.serverDocuments.map(item =>
          item.id === documentId ? { ...item, favorite: doc.favorite } : item,
        ),
      }))
      toast.error((error as Error)?.message || '收藏失败')
    }
  },

  removeDocument: async documentId => {
    const doc = get().documents.find(item => item.id === documentId)
    if (doc?.source === 'local') {
      set(state => ({
        documents: state.documents.filter(item => item.id !== documentId),
        localDocuments: state.localDocuments.filter(item => item.id !== documentId),
        documentsTotal: Math.max(0, state.documentsTotal - 1),
      }))
      toast.success('已从本地列表移除')
      return
    }
    try {
      await workspaceApi.deleteDocument(documentId)
    } catch (error) {
      toast.error((error as Error)?.message || '删除失败')
      return
    }
    set(state => ({
      documents: state.documents.filter(item => item.id !== documentId),
      serverDocuments: state.serverDocuments.filter(item => item.id !== documentId),
      documentsTotal: Math.max(0, state.documentsTotal - 1),
    }))
    toast.success('笔记已删除')
  },

  getDocumentById: async documentId => {
    const cached =
      get().documents.find(item => item.id === documentId) ||
      get().localDocuments.find(item => item.id === documentId)
    if (cached?.content) return cached

    try {
      const raw = await workspaceApi.getDocument(documentId)
      const doc = normalizeDocument(raw)
      if (doc) {
        set(state => ({
          documents: state.documents.some(item => item.id === doc.id)
            ? state.documents.map(item => (item.id === doc.id ? doc : item))
            : [doc, ...state.documents],
        }))
        return doc
      }
    } catch (error) {
      if (!isUnsupportedError(error)) {
        throw error
      }
    }
    return cached ?? null
  },

  setTaskQuery: patch => set(state => ({ taskQuery: { ...state.taskQuery, ...patch } })),
  setDocumentQuery: patch =>
    set(state => ({ documentQuery: { ...state.documentQuery, ...patch } })),
}))

/* ------------------------------------------------------------------ */
/* 默认模型（收件箱不强制选模型）                                      */
/* ------------------------------------------------------------------ */

export interface DefaultModel {
  model_name: string
  provider_id: string
}

export const resolveDefaultModel = (): DefaultModel | null => {
  const list = useModelStore.getState().modelList
  let saved: DefaultModel | null = null
  try {
    const raw = localStorage.getItem(DEFAULT_MODEL_KEY)
    if (raw) saved = JSON.parse(raw) as DefaultModel
  } catch {
    saved = null
  }
  const matched = saved
    ? list.find(item => item.model_name === saved!.model_name && item.provider_id === saved!.provider_id)
    : null
  const model = matched || list[0]
  return model ? { model_name: model.model_name, provider_id: model.provider_id } : null
}

export const saveDefaultModel = (model: DefaultModel) => {
  try {
    localStorage.setItem(DEFAULT_MODEL_KEY, JSON.stringify(model))
  } catch {
    /* ignore */
  }
}
