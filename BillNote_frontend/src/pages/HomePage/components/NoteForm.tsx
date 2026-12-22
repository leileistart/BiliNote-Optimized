/* NoteForm.tsx ---------------------------------------------------- */
import {
  Form,
  FormControl,
  FormField,
  FormItem,
  FormMessage,
} from '@/components/ui/form.tsx'
import { useEffect, useMemo, useRef, useState } from 'react'
import { useForm, useWatch, type FieldErrors, type Resolver } from 'react-hook-form'
import { zodResolver } from '@hookform/resolvers/zod'
import { z } from 'zod'

import { AlertTriangle, ChevronDown, History as HistoryIcon, Info, Loader2, Plus, Sparkles } from 'lucide-react'
import { generateNote } from '@/services/note.ts'
import { useTaskStore } from '@/store/taskStore'
import { useModelStore } from '@/store/modelStore'
import { Checkbox } from '@/components/ui/checkbox.tsx'
import { ScrollArea } from '@/components/ui/scroll-area.tsx'
import { Button } from '@/components/ui/button.tsx'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select.tsx'
import { Input } from '@/components/ui/input.tsx'
import { Textarea } from '@/components/ui/textarea.tsx'
import {
  noteFormats,
  videoPlatforms,
  platformMediaType,
  platformNoteType,
  primaryNoteStyleTypes,
  moreNoteStyleTypes,
  noteStyleTypes,
  noteDepths,
  noteStyleTypeLabel,
  noteDepthLabel,
  noteDepthRange,
  defaultDepthFor,
  recommendNoteStyle,
  NOTE_STYLE_TYPE_VALUES,
  NOTE_DEPTH_VALUES,
  resolveNoteStyleMeta,
  type MediaType,
  type NoteStyleType,
  type NoteDepth,
} from '@/constant/note.ts'
import { trackNoteStyleSelection } from '@/lib/noteAnalytics'
import { useNavigate } from 'react-router-dom'
import toast from 'react-hot-toast'
import { cn } from '@/lib/utils'
import { detectPlatform, extractFirstUrl } from '@/utils'
import UploadField from '@/pages/HomePage/components/UploadField.tsx'
import TranscribeOptions, {
  DEFAULT_TRANSCRIBE_OPTIONS,
  type TranscribeOptionsValue,
} from '@/components/TranscribeOptions'

/* -------------------- 校验 Schema -------------------- */
const formSchema = z
  .object({
    video_url: z.string().optional(),
    platform: z.string().nonempty('请选择平台'),
    /** 提交给后端的内容形态；小红书无法确定视频/图文时为 null，由后端识别 */
    note_type: z.enum(['video', 'audio', 'images']).nullable().optional(),
    quality: z.enum(['fast', 'medium', 'slow']),
    screenshot: z.boolean().optional(),
    link: z.boolean().optional(),
    model_name: z.string().optional(),
    format: z.array(z.string()).default([]),
    /** 兼容历史任务：旧 style 仅用于回显折算，新提交使用类型 + 深度 */
    style: z.string().optional(),
    note_style_type: z.enum(NOTE_STYLE_TYPE_VALUES),
    note_depth: z.enum(NOTE_DEPTH_VALUES),
    extras: z.string().optional(),
    video_understanding: z.boolean().optional(),
    video_interval: z.coerce.number().min(1).max(30).default(6).optional(),
    grid_size: z
      .tuple([z.coerce.number().min(1).max(10), z.coerce.number().min(1).max(10)])
      .default([2, 2])
      .optional(),
    /** 单任务转写策略：空 = 跟随全局「音频转写配置」 */
    transcriber_type: z.string().optional(),
    whisper_model_size: z.string().optional(),
    whisper_device: z.enum(['auto', 'cpu', 'cuda']).optional(),
    language: z.string().optional(),
  })
  .superRefine(({ video_url, platform }, ctx) => {
    if (platform === 'local') {
      if (!video_url) {
        ctx.addIssue({ code: 'custom', message: '本地视频路径不能为空', path: ['video_url'] })
      }
    }
    else {
      if (!video_url) {
        ctx.addIssue({ code: 'custom', message: '视频链接不能为空', path: ['video_url'] })
      }
      else {
        try {
          const url = new URL(video_url)
          if (!['http:', 'https:'].includes(url.protocol))
            throw new Error()
        }
        catch {
          ctx.addIssue({ code: 'custom', message: '请输入正确的视频链接', path: ['video_url'] })
        }
      }
    }
  })

export type NoteFormValues = z.infer<typeof formSchema>

const makeDefaultValues = (modelName = ''): NoteFormValues => ({
  platform: 'bilibili',
  video_url: '',
  note_type: 'video',
  quality: 'medium',
  model_name: modelName,
  note_style_type: 'general',
  note_depth: 'standard',
  video_interval: 6,
  grid_size: [2, 2],
  format: [],
  screenshot: false,
  link: false,
  video_understanding: false,
  extras: '',
  ...DEFAULT_TRANSCRIBE_OPTIONS,
})

const platformName = (value: string) =>
  videoPlatforms.find(p => p.value === value)?.label || value

const formatTaskTime = (iso?: string) => {
  if (!iso) return ''
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return ''
  return d.toLocaleString('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  })
}

/* -------------------- 可复用小组件 -------------------- */
const SectionTitle = ({ title, desc }: { title: string; desc?: string }) => (
  <div className="mb-2">
    <h3 className="text-sm font-medium">{title}</h3>
    {/* 说明直接写在页面上，不放进 hover tooltip，触屏/键盘用户也看得到 */}
    {desc && <p className="text-muted-foreground mt-0.5 text-xs leading-relaxed">{desc}</p>}
  </div>
)

const Notice = ({
  tone = 'info',
  children,
}: {
  tone?: 'info' | 'warn' | 'error'
  children: React.ReactNode
}) => (
  <div
    role={tone === 'error' ? 'alert' : undefined}
    className={cn(
      'flex items-start gap-2 rounded-md border px-2.5 py-2 text-xs leading-relaxed',
      tone === 'info' && 'border-input bg-muted/50 text-muted-foreground',
      tone === 'warn' && 'border-amber-500/40 bg-amber-500/10 text-amber-700 dark:text-amber-300',
      tone === 'error' && 'border-destructive/40 bg-destructive/5 text-destructive',
    )}
  >
    <Info className="mt-0.5 h-3.5 w-3.5 shrink-0" />
    <div className="min-w-0 flex-1">{children}</div>
  </div>
)

const ChoiceCard = ({
  selected,
  label,
  desc,
  badge,
  onClick,
}: {
  selected: boolean
  label: string
  desc?: string
  badge?: string
  onClick: () => void
}) => (
  <button
    type="button"
    aria-pressed={selected}
    onClick={onClick}
    className={cn(
      'border-border min-w-0 rounded-lg border px-2.5 py-2 text-left transition-colors',
      'hover:bg-accent/40 focus-visible:ring-ring/50 focus-visible:ring-[3px] focus-visible:outline-none',
      selected && 'border-primary/60 bg-primary/5',
    )}
  >
    <span className="flex min-w-0 items-center gap-1.5">
      <span className="truncate text-sm font-medium">{label}</span>
      {badge && (
        <span className="bg-primary/10 text-primary shrink-0 rounded px-1 py-0.5 text-[10px] leading-none">
          {badge}
        </span>
      )}
    </span>
    {desc && (
      <span className="text-muted-foreground mt-0.5 line-clamp-2 block text-xs leading-snug">
        {desc}
      </span>
    )}
  </button>
)

/* -------------------- 主组件 -------------------- */
const NoteForm = () => {
  const navigate = useNavigate()

  /* ---- 全局状态（用细粒度 selector，避免流式 token 每次都重渲染整个表单） ---- */
  const addPendingTask = useTaskStore(s => s.addPendingTask)
  const setCurrentTask = useTaskStore(s => s.setCurrentTask)
  const retryTask = useTaskStore(s => s.retryTask)
  const currentTaskId = useTaskStore(s => s.currentTaskId)
  const currentTaskStatus = useTaskStore(s => s.tasks.find(t => t.id === s.currentTaskId)?.status)
  const currentTaskCreatedAt = useTaskStore(
    s => s.tasks.find(t => t.id === s.currentTaskId)?.createdAt,
  )
  const currentTaskErrorTitle = useTaskStore(
    s => s.tasks.find(t => t.id === s.currentTaskId)?.errorTitle,
  )
  const currentTaskProgress = useTaskStore(s => s.tasks.find(t => t.id === s.currentTaskId)?.progress)
  const currentTaskFormData = useTaskStore(
    s => s.tasks.find(t => t.id === s.currentTaskId)?.formData,
  )

  const modelList = useModelStore(s => s.modelList)
  const loadEnabledModels = useModelStore(s => s.loadEnabledModels)

  /* ---- 本地 UI 状态 ---- */
  const [isUploading, setIsUploading] = useState(false)
  const [showAdvanced, setShowAdvanced] = useState(false)
  const [showMoreTypes, setShowMoreTypes] = useState(false)
  /** 原始输入（可能是带标题的整段分享文案），用于类型自动推荐 */
  const [rawLinkText, setRawLinkText] = useState('')
  const [linkHint, setLinkHint] = useState('')
  /** 小红书未配置 Cookie 时的三段中文引导（提交失败后用） */
  const [cookieError, setCookieError] = useState<{
    title: string
    detail: string
    suggestion: string
  } | null>(null)
  // 用户手动改过平台后，不再被链接自动识别覆盖（保留手动更正能力）
  const platformPinnedRef = useRef(false)
  // 用户手动选过类型 / 深度后，自动推荐不再覆盖
  const typePinnedRef = useRef(false)
  const depthPinnedRef = useRef(false)

  /* ---- 表单 ---- */
  const form = useForm<NoteFormValues>({
    // schema 里有 .default()，zod 的输入/输出类型不完全一致，这里按输出类型断言
    resolver: zodResolver(formSchema) as unknown as Resolver<NoteFormValues>,
    defaultValues: makeDefaultValues(modelList[0]?.model_name || ''),
  })

  const platform = (useWatch({ control: form.control, name: 'platform' }) as string) || 'bilibili'
  /** 平台对应的内容形态：小宇宙=纯音频，小红书=图文，其余=视频 */
  const mediaType: MediaType = platformMediaType(platform)
  /** 提交给后端的 note_type：小红书为 null（由后端识别视频/图文） */
  const noteType = platformNoteType(platform)
  const isAudioPlatform = mediaType === 'audio'
  const isImageTextPlatform = mediaType === 'images'
  const videoUrl = (useWatch({ control: form.control, name: 'video_url' }) as string) || ''
  const videoUnderstandingEnabled = useWatch({
    control: form.control,
    name: 'video_understanding',
  })
  const formatValue = (useWatch({ control: form.control, name: 'format' }) as string[]) || []
  const noteStyleTypeValue =
    (useWatch({ control: form.control, name: 'note_style_type' }) as NoteStyleType) || 'general'
  const noteDepthValue =
    (useWatch({ control: form.control, name: 'note_depth' }) as NoteDepth) || 'standard'
  const modelValue = useWatch({ control: form.control, name: 'model_name' })
  const transcribeTypeValue = useWatch({ control: form.control, name: 'transcriber_type' })
  const whisperModelSizeValue = useWatch({ control: form.control, name: 'whisper_model_size' })
  const whisperDeviceValue = useWatch({ control: form.control, name: 'whisper_device' })
  const languageValue = useWatch({ control: form.control, name: 'language' })
  const transcribeValue: TranscribeOptionsValue = {
    transcriber_type: transcribeTypeValue || '',
    whisper_model_size: whisperModelSizeValue || '',
    whisper_device: (whisperDeviceValue as TranscribeOptionsValue['whisper_device']) || 'auto',
    language: languageValue || 'auto',
  }

  // 自动推荐只基于标题/分享文案给类型，不给深度打分
  const recommendation = useMemo(
    () => recommendNoteStyle(rawLinkText || videoUrl),
    [rawLinkText, videoUrl],
  )

  // 模型列表是异步加载的，表单里的 model_name 初始为空：
  // 这里用「表单值 → 列表第一个」兜底，保证下拉框展示和提交 payload 都不会是空模型
  const effectiveModelName = modelValue || modelList[0]?.model_name || ''

  const generating =
    !!currentTaskStatus &&
    !['SUCCESS', 'FAILED', 'INTERRUPTED', 'CANCELLED'].includes(currentTaskStatus)
  const taskFinished =
    currentTaskStatus === 'SUCCESS' ||
    currentTaskStatus === 'FAILED' ||
    currentTaskStatus === 'INTERRUPTED' ||
    currentTaskStatus === 'CANCELLED'
  // 历史态：正在看一个已经跑完的任务（成功/失败），改参数重新生成会产生新版本
  const historyMode = !!currentTaskId && taskFinished
  const hasModel = modelList.length > 0
  const detectedPlatform = detectPlatform(videoUrl)
  const platformMismatch =
    !!detectedPlatform && platform !== 'local' && platform !== detectedPlatform

  /* ---- 副作用 ---- */
  useEffect(() => {
    loadEnabledModels()
  }, [])

  // 链接一变就自动识别平台（用户手动选过则不再覆盖）
  useEffect(() => {
    if (platformPinnedRef.current) return
    if (!detectedPlatform) return
    if (form.getValues('platform') === detectedPlatform) return
    form.setValue('platform', detectedPlatform)
  }, [detectedPlatform])

  // 平台 → note_type 同步（含链接自动识别平台的场景），提交时透传给后端
  useEffect(() => {
    if (form.getValues('note_type') !== noteType) form.setValue('note_type', noteType)
  }, [noteType, form])

  // 类型自动推荐：只改类型不直接改深度；用户手动选过类型后不再覆盖
  useEffect(() => {
    if (!recommendation || typePinnedRef.current) return
    const nextType = recommendation.type
    if (form.getValues('note_style_type') === nextType) return
    const nextDepth = depthPinnedRef.current
      ? form.getValues('note_depth')
      : defaultDepthFor(nextType)
    form.setValue('note_style_type', nextType)
    form.setValue('note_depth', nextDepth)
    trackNoteStyleSelection({
      note_style_type: nextType,
      note_depth: nextDepth,
      source: 'recommend',
    })
  }, [recommendation?.type, form])

  // 选中历史任务时把参数回填到表单（旧 style 自动折算成类型 / 深度）
  useEffect(() => {
    if (!currentTaskId || !currentTaskFormData) return
    platformPinnedRef.current = true
    typePinnedRef.current = true
    depthPinnedRef.current = true
    const raw = currentTaskFormData as Partial<NoteFormValues> & {
      style?: string
      note_style_type?: string
      note_depth?: string
    }
    const meta = resolveNoteStyleMeta(raw)
    form.reset({
      ...makeDefaultValues(modelList[0]?.model_name || ''),
      ...raw,
      note_style_type: meta.noteStyleType,
      note_depth: meta.noteDepth,
    } as NoteFormValues)
    setRawLinkText(raw.video_url || '')
  }, [currentTaskId, currentTaskFormData])

  /* ---- 交互 ---- */
  const goModelAdd = () => navigate('/settings/model')

  const handlePlatformChange = (value: string) => {
    platformPinnedRef.current = true
    form.setValue('platform', value)
    setCookieError(null)
    const nextMediaType = platformMediaType(value)
    // 本地视频 / 小红书图文没有可跳转的原片时间点，顺手取消已勾选
    if (value === 'local' || nextMediaType === 'images') {
      form.setValue(
        'format',
        (form.getValues('format') || []).filter(f => f !== 'link'),
      )
    }
    // 小宇宙是纯音频，没有画面：关闭视频理解并取消截图
    if (nextMediaType === 'audio') {
      form.setValue('video_understanding', false)
      form.setValue(
        'format',
        (form.getValues('format') || []).filter(f => f !== 'screenshot'),
      )
    }
  }

  const handleLinkChange = (raw: string, onChange: (v: string) => void) => {
    setRawLinkText(raw)
    const extracted = extractFirstUrl(raw)
    if (extracted && extracted !== raw.trim()) {
      onChange(extracted)
      setLinkHint('已从分享文案中提取链接')
      return
    }
    onChange(raw)
    if (linkHint) setLinkHint('')
  }

  const applyStyleType = (nextType: NoteStyleType, source: 'type' | 'recommend' = 'type') => {
    typePinnedRef.current = true
    const nextDepth = depthPinnedRef.current
      ? form.getValues('note_depth')
      : defaultDepthFor(nextType)
    form.setValue('note_style_type', nextType)
    form.setValue('note_depth', nextDepth)
    trackNoteStyleSelection({
      note_style_type: nextType,
      note_depth: nextDepth,
      source,
    })
  }

  const applyDepth = (nextDepth: NoteDepth) => {
    depthPinnedRef.current = true
    form.setValue('note_depth', nextDepth)
    trackNoteStyleSelection({
      note_style_type: form.getValues('note_style_type'),
      note_depth: nextDepth,
      source: 'depth',
    })
  }

  const handleVideoUnderstandingChange = (checked: boolean) => {
    // 纯音频平台（小宇宙）没有画面，忽略勾选
    if (isAudioPlatform) return
    form.setValue('video_understanding', checked)
  }

  const handleCreateNew = () => {
    setCurrentTask(null)
    form.reset(makeDefaultValues(modelList[0]?.model_name || ''))
    platformPinnedRef.current = false
    typePinnedRef.current = false
    depthPinnedRef.current = false
    setRawLinkText('')
    setLinkHint('')
    setShowAdvanced(false)
    setShowMoreTypes(false)
    toast.success('已清空表单，可以开始新的笔记')
  }

  /* ---- 提交 ---- */
  const blockers: string[] = []
  if (!hasModel) blockers.push('还没有可用模型，请先添加模型')
  if (generating) blockers.push('任务正在进行中，请等待完成')
  if (isUploading) blockers.push('本地视频正在上传，请等待上传完成')
  if (platformMismatch) blockers.push(`链接与所选平台不一致，请更正为「${platformName(detectedPlatform!)}」`)

  const onSubmit = async (values: NoteFormValues) => {
    setCookieError(null)
    if (platformMismatch) {
      toast.error('链接与所选平台不匹配，请先更正平台')
      return
    }
    const model =
      modelList.find(m => m.model_name === values.model_name) ||
      modelList.find(m => m.model_name === effectiveModelName) ||
      modelList[0]
    if (!model) {
      toast.error('请先添加并启用一个模型')
      return
    }

    // 新契约：类型 / 深度；旧 style 仅用于历史回显，不再提交
    const { style: _legacyStyle, ...formValues } = values
    const payload = {
      ...formValues,
      note_style_type: values.note_style_type,
      note_depth: values.note_depth,
      // 小红书留空交给后端识别；小宇宙 audio；其余 video
      note_type: platformNoteType(values.platform),
      video_url: values.video_url || '',
      grid_size: values.grid_size ?? [2, 2],
      // 截图是「正文插图」开关，独立于「视频理解」（画面辅助总结）
      screenshot: (values.format || []).includes('screenshot'),
      model_name: model.model_name,
      provider_id: model.provider_id,
      task_id: currentTaskId || '',
    }

    if (currentTaskId) {
      retryTask(currentTaskId, { payload })
      return
    }

    try {
      const data = (await generateNote(payload)) as unknown as { task_id: string }
      addPendingTask(data.task_id, values.platform, payload)
    }
    catch (e: any) {
      // 就绪门禁：本地转写模型还没下载好。后端返回 reason='transcriber_model_not_ready'，
      // 引导用户去「设置 → 音频转写配置」下载，而不是留一个静默失败的任务。
      if (e?.data?.reason === 'transcriber_model_not_ready') {
        const downloading = e?.data?.downloading
        toast.error(
          downloading
            ? '转写模型正在下载中，请稍候再提交'
            : '转写模型尚未下载，请先去「音频转写配置」页下载',
        )
        if (!downloading) navigate('/settings/transcriber')
        return
      }
      // 小红书需要登录 Cookie：后端返回 cookie 类错误时，给出三段中文引导 +
      // 直达「设置 → 下载配置 → 小红书」的入口，别让用户对着一条英文报错猜。
      const errData = e?.data ?? {}
      const errText = `${errData.code ?? errData.reason ?? e?.code ?? ''} ${errData.detail ?? ''} ${e?.msg ?? ''}`
      if (values.platform === 'xiaohongshu' && /cookie/i.test(errText)) {
        setCookieError({
          title: errData.title || e?.msg || '小红书需要登录 Cookie',
          detail:
            errData.detail ||
            '未检测到有效的小红书 Cookie，或 Cookie 已过期，无法抓取图文内容',
          suggestion:
            errData.suggestion ||
            '请前往「设置 → 下载配置 → 小红书」粘贴浏览器中的 Cookie，保存后重试',
        })
        return
      }
      console.error('提交任务失败：', e)
      toast.error(e?.msg || '提交失败，请稍后重试')
    }
  }

  const onInvalid = (errors: FieldErrors<NoteFormValues>) => {
    const firstKey = Object.keys(errors)[0]
    const firstError = firstKey ? (errors as any)[firstKey]?.message : ''
    toast.error(firstError ? String(firstError) : '请补全信息后再提交')
    if (firstKey) {
      try {
        form.setFocus(firstKey as keyof NoteFormValues)
      }
      catch {
        /* 复合字段（如 grid_size）无法聚焦，忽略 */
      }
    }
  }

  /* ---- 顶部状态条文案 ---- */
  const statusText = (() => {
    // 显式放宽成 string：后面同时比较 FAILED / INTERRUPTED，避免字面量类型收窄误报
    const taskStatusText: string = currentTaskStatus || ''
    if (generating) {
      const phaseMap: Record<string, string> = {
        PENDING: '任务排队中',
        RUNNING: '正在处理',
        PARSING: '正在解析链接',
        DOWNLOADING:
          mediaType === 'images'
            ? '正在抓取图文'
            : mediaType === 'audio'
              ? '正在获取音频'
              : '正在下载音视频',
        TRANSCRIBING: mediaType === 'images' ? '正在整理文字' : '正在转写文字',
        SUMMARIZING: '正在总结内容',
        SAVING: '正在保存笔记',
      }
      return {
        tone: 'running' as const,
        title: phaseMap[currentTaskStatus || 'PENDING'] || '正在处理',
        desc: `进度${currentTaskProgress != null ? ` ${currentTaskProgress}%` : '进行中'}，可在右侧查看实时日志`,
      }
    }
    if (historyMode && (taskStatusText === 'FAILED' || taskStatusText === 'INTERRUPTED')) {
      return {
        tone: 'failed' as const,
        title: taskStatusText === 'INTERRUPTED' ? '上次任务被中断' : '上次生成失败',
        desc: currentTaskErrorTitle
          ? `${currentTaskErrorTitle}，可调整参数后重新生成`
          : '可调整参数后重新生成',
      }
    }
    if (historyMode) {
      return {
        tone: 'done' as const,
        title: '查看历史版本',
        desc: '这组参数来自历史任务，重新生成会在该任务下新增一个版本',
      }
    }
    if (!hasModel) {
      return {
        tone: 'blocked' as const,
        title: '新建笔记',
        desc: '还没有可用模型，添加后即可生成',
      }
    }
    return {
      tone: 'idle' as const,
      title: '新建笔记',
      desc: '填链接或上传视频，选好模型与风格，点底部按钮生成',
    }
  })()

  const ctaLabel = generating ? '正在生成…' : currentTaskId ? '重新生成' : '生成笔记'
  const canSubmit = blockers.length === 0
  const recommendedType = recommendation?.type
  const recommendedMeta = recommendedType
    ? noteStyleTypes.find(item => item.value === recommendedType)
    : undefined
  const recommendedFolded = Boolean(recommendedMeta && !recommendedMeta.primary)

  /* ---- 输出选项的禁用原因（直接写在页面上的可见文案，不藏在 tooltip 里） ---- */
  const disabledReasons: Record<string, string> = {}
  if (platform === 'local') disabledReasons.link = '本地视频没有原片链接'
  if (isImageTextPlatform) disabledReasons.link = '小红书图文不生成时间戳跳转'
  if (isAudioPlatform) disabledReasons.screenshot = '纯音频没有画面可截图'

  /* -------------------- 渲染 -------------------- */
  return (
    <div className="text-foreground flex h-full min-h-0 flex-col">
      <Form {...form}>
        <form
          onSubmit={form.handleSubmit(onSubmit, onInvalid)}
          className="flex h-full min-h-0 flex-col"
        >
          {/* 顶部状态条 */}
          <div className="shrink-0 border-b border-border px-4 py-2.5">
            <div className="flex items-center justify-between gap-2">
              <div className="flex min-w-0 items-center gap-2">
                <span
                  aria-hidden
                  className={cn(
                    'h-2 w-2 shrink-0 rounded-full',
                    statusText.tone === 'running' && 'bg-primary animate-pulse',
                    statusText.tone === 'done' && 'bg-emerald-500',
                    statusText.tone === 'failed' && 'bg-destructive',
                    statusText.tone === 'blocked' && 'bg-amber-500',
                    statusText.tone === 'idle' && 'bg-muted-foreground/50',
                  )}
                />
                <span className="truncate text-sm font-medium" aria-live="polite">
                  {statusText.title}
                </span>
              </div>
              <span className="text-muted-foreground bg-muted/60 shrink-0 rounded px-1.5 py-0.5 text-[11px]">
                {platform === 'local' ? '本地视频' : platformName(platform)}
              </span>
            </div>
            <p className="text-muted-foreground mt-1 line-clamp-2 text-xs">{statusText.desc}</p>
          </div>

          {/* 历史态横幅 */}
          {historyMode && (
            <div className="bg-muted/60 flex shrink-0 items-start gap-2 border-b border-input px-4 py-2">
              <HistoryIcon className="text-muted-foreground mt-0.5 h-3.5 w-3.5 shrink-0" />
              <p className="text-muted-foreground min-w-0 flex-1 text-xs leading-relaxed">
                正在查看 <b className="text-foreground">{formatTaskTime(currentTaskCreatedAt)}</b>{' '}
                的版本，修改参数将生成新版本。
              </p>
              <button
                type="button"
                onClick={handleCreateNew}
                className="text-primary shrink-0 rounded text-xs font-medium hover:underline focus-visible:ring-ring/50 focus-visible:ring-[3px] focus-visible:outline-none"
                aria-label="退出历史版本，回到新建笔记"
              >
                退出
              </button>
            </div>
          )}

          {/* 可滚动表单区 */}
          <ScrollArea className="min-h-0 flex-1">
            <div className="@container space-y-4 px-4 py-4">
              {/* 1. 链接 / 上传 */}
              <section>
                <SectionTitle
                  title={isImageTextPlatform ? '图文链接' : isAudioPlatform ? '播客链接' : '视频链接'}
                  desc="支持哔哩哔哩、YouTube、抖音、快手、小红书、小宇宙播客，也可以直接上传本地视频"
                />
                <div className="space-y-2">
                  <FormField
                    control={form.control}
                    name="platform"
                    render={({ field }) => (
                      <FormItem>
                        <Select
                          disabled={!!currentTaskId}
                          value={field.value}
                          onValueChange={handlePlatformChange}
                        >
                          <FormControl>
                            <SelectTrigger
                              className="w-full"
                              aria-label="选择视频平台"
                            >
                              <SelectValue />
                            </SelectTrigger>
                          </FormControl>
                          <SelectContent>
                            {videoPlatforms?.map(p => (
                              <SelectItem key={p.value} value={p.value}>
                                <div className="flex items-center justify-center gap-2">
                                  <div className="h-4 w-4">{p.logo()}</div>
                                  <span>{p.label}</span>
                                </div>
                              </SelectItem>
                            ))}
                          </SelectContent>
                        </Select>
                        <FormMessage />
                      </FormItem>
                    )}
                  />

                  <FormField
                    control={form.control}
                    name="video_url"
                    render={({ field }) => (
                      <FormItem>
                        {platform === 'local' ? (
                          <UploadField
                            value={field.value || ''}
                            disabled={!!currentTaskId}
                            onChange={url => field.onChange(url)}
                            onClear={() => field.onChange('')}
                            onBusyChange={setIsUploading}
                          />
                        ) : (
                          <FormControl>
                            <Input
                              disabled={!!currentTaskId}
                              placeholder={
                                isImageTextPlatform
                                  ? '粘贴小红书图文链接或整段分享文案，例如 https://www.xiaohongshu.com/explore/xxx'
                                  : isAudioPlatform
                                    ? '粘贴小宇宙播客链接，例如 https://www.xiaoyuzhoufm.com/episode/xxx'
                                    : '粘贴视频链接或整段分享文案，例如 https://www.bilibili.com/video/BV1xx411c7mD'
                              }
                              aria-label={isImageTextPlatform ? '图文链接' : isAudioPlatform ? '播客链接' : '视频链接'}
                              value={field.value || ''}
                              onChange={e => handleLinkChange(e.target.value, field.onChange)}
                              onBlur={field.onBlur}
                              name={field.name}
                            />
                          </FormControl>
                        )}
                        <FormMessage />
                      </FormItem>
                    )}
                  />

                  {linkHint && <Notice tone="info">{linkHint}</Notice>}

                  {detectedPlatform && !platformMismatch && platform !== 'local' && (
                    <p className="text-muted-foreground text-xs">
                      已识别为「{platformName(detectedPlatform)}」平台
                      {platformPinnedRef.current && '（你手动选择的平台优先）'}
                    </p>
                  )}

                  {platformMismatch && (
                    <Notice tone="warn">
                      <p>
                        链接看起来是「{platformName(detectedPlatform!)}」的视频，当前选的是「
                        {platformName(platform)}」。
                      </p>
                      <button
                        type="button"
                        className="mt-1 font-medium underline underline-offset-2"
                        onClick={() => {
                          form.setValue('platform', detectedPlatform!)
                          platformPinnedRef.current = false
                        }}
                      >
                        更正为「{platformName(detectedPlatform!)}」
                      </button>
                    </Notice>
                  )}

                  {cookieError && (
                    <div
                      role="alert"
                      className="border-destructive/40 bg-destructive/5 text-destructive rounded-md border px-2.5 py-2 text-xs leading-relaxed"
                    >
                      <p className="font-medium">{cookieError.title}</p>
                      <p className="mt-1">{cookieError.detail}</p>
                      <p className="mt-1">{cookieError.suggestion}</p>
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        className="mt-2 h-7 text-xs"
                        onClick={() => navigate('/settings/download/xiaohongshu')}
                      >
                        去「设置 → 下载配置」填写小红书 Cookie
                      </Button>
                    </div>
                  )}

                  {!!currentTaskId && (
                    <p className="text-muted-foreground text-xs">
                      当前任务已固定链接，要换链接请点下方的「新建笔记」。
                    </p>
                  )}
                </div>
              </section>

              {/* 2. 模型与笔记类型 */}
              <section>
                <SectionTitle
                  title="模型与笔记类型"
                  desc="模型决定质量；笔记类型决定结构，深度决定篇幅"
                />
                <div className="space-y-3">
                  {hasModel ? (
                    <FormField
                      control={form.control}
                      name="model_name"
                      render={({ field }) => (
                        <FormItem>
                          <Select
                            onOpenChange={() => loadEnabledModels()}
                            value={effectiveModelName}
                            onValueChange={field.onChange}
                          >
                            <FormControl>
                              <SelectTrigger
                                className="w-full min-w-0 truncate"
                                aria-label="选择模型"
                              >
                                <SelectValue placeholder="选择模型" />
                              </SelectTrigger>
                            </FormControl>
                            <SelectContent>
                              {modelList.map(m => (
                                <SelectItem key={m.id} value={m.model_name}>
                                  {m.model_name}
                                </SelectItem>
                              ))}
                            </SelectContent>
                          </Select>
                          <FormMessage />
                        </FormItem>
                      )}
                    />
                  ) : (
                    <div className="border-input bg-muted/40 flex flex-col items-start gap-2 rounded-lg border border-dashed px-3 py-3">
                      <div className="flex items-center gap-2">
                        <Sparkles className="text-primary h-4 w-4" />
                        <p className="text-sm font-medium">还没有可用模型</p>
                      </div>
                      <p className="text-muted-foreground text-xs leading-relaxed">
                        生成笔记需要一个大模型。先在「模型供应商」里添加供应商和模型，并勾选启用。
                      </p>
                      <Button type="button" size="sm" variant="outline" onClick={goModelAdd}>
                        去添加模型
                      </Button>
                    </div>
                  )}

                  {/* 笔记类型 */}
                  <div className="space-y-2">
                    <div className="flex flex-wrap items-center justify-between gap-x-2 gap-y-1">
                      <p className="text-sm font-medium">笔记类型</p>
                      {recommendedMeta && (
                        <span className="text-muted-foreground text-[11px]">
                          已按标题推荐「{recommendedMeta.label}」
                        </span>
                      )}
                    </div>
                    <div className="grid grid-cols-1 gap-2 @[320px]:grid-cols-2">
                      {primaryNoteStyleTypes.map(item => (
                        <ChoiceCard
                          key={item.value}
                          selected={noteStyleTypeValue === item.value}
                          label={item.label}
                          desc={item.desc}
                          badge={recommendedType === item.value ? '推荐' : undefined}
                          onClick={() => applyStyleType(item.value)}
                        />
                      ))}
                    </div>

                    {recommendedFolded && recommendedMeta && (
                      <div className="border-primary/30 bg-primary/5 rounded-md border px-2 py-1.5">
                        <p className="text-muted-foreground mb-1 text-[11px]">推荐（更多类型）</p>
                        <ChoiceCard
                          selected={noteStyleTypeValue === recommendedMeta.value}
                          label={recommendedMeta.label}
                          desc={recommendedMeta.desc}
                          badge="推荐"
                          onClick={() => {
                            applyStyleType(recommendedMeta.value, 'recommend')
                            setShowMoreTypes(true)
                          }}
                        />
                      </div>
                    )}

                    <button
                      type="button"
                      onClick={() => setShowMoreTypes(value => !value)}
                      aria-expanded={showMoreTypes}
                      className="text-muted-foreground hover:text-foreground flex w-full items-center justify-between gap-2 rounded-md px-1 py-1 text-xs focus-visible:ring-ring/50 focus-visible:ring-[3px] focus-visible:outline-none"
                    >
                      <span>{showMoreTypes ? '收起更多类型' : '更多类型'}</span>
                      <span className="flex items-center gap-1">
                        {showMoreTypes ? '学术 / 会议 / 生活' : '学术、会议纪要、生活记录'}
                        <ChevronDown
                          className={cn('h-3.5 w-3.5 transition-transform', showMoreTypes && 'rotate-180')}
                        />
                      </span>
                    </button>
                    {showMoreTypes && (
                      <div className="grid grid-cols-1 gap-2 @[320px]:grid-cols-3">
                        {moreNoteStyleTypes.map(item => (
                          <ChoiceCard
                            key={item.value}
                            selected={noteStyleTypeValue === item.value}
                            label={item.label}
                            desc={item.desc}
                            badge={recommendedType === item.value ? '推荐' : undefined}
                            onClick={() => applyStyleType(item.value)}
                          />
                        ))}
                      </div>
                    )}
                  </div>

                  {/* 笔记深度 */}
                  <div className="space-y-2">
                    <p className="text-sm font-medium">笔记深度</p>
                    <div className="grid grid-cols-1 gap-2 @[320px]:grid-cols-3">
                      {noteDepths.map(item => {
                        const selected = noteDepthValue === item.value
                        return (
                          <button
                            key={item.value}
                            type="button"
                            aria-pressed={selected}
                            aria-label={`笔记深度 ${item.label}（${item.range}）`}
                            onClick={() => applyDepth(item.value)}
                            className={cn(
                              'border-border min-w-0 rounded-lg border px-2.5 py-2 text-left transition-colors',
                              'hover:bg-accent/40 focus-visible:ring-ring/50 focus-visible:ring-[3px] focus-visible:outline-none',
                              selected && 'border-primary/60 bg-primary/5',
                            )}
                          >
                            <span className="block truncate text-sm font-medium">{item.label}</span>
                            <span className="text-muted-foreground mt-0.5 block truncate text-xs">
                              {item.range}
                            </span>
                          </button>
                        )
                      })}
                    </div>
                  </div>
                </div>
              </section>

              {/* 3. 输出选项 */}
              <section>
                <SectionTitle title="输出选项" desc="选择笔记里要包含哪些元素" />
                <FormField
                  control={form.control}
                  name="format"
                  render={({ field }) => (
                    <FormItem>
                      <div className="flex flex-wrap gap-2">
                        {noteFormats.map(({ label, value: v }) => {
                          const reason = disabledReasons[v]
                          const checked = (field.value || []).includes(v)
                          return (
                            <label
                              key={v}
                              className={cn(
                                'border-border flex items-center gap-2 rounded-md border px-2.5 py-1.5 text-sm',
                                reason ? 'cursor-not-allowed opacity-60' : 'cursor-pointer',
                                checked && !reason && 'border-primary/60 bg-primary/5',
                              )}
                              title={reason || undefined}
                            >
                              <Checkbox
                                checked={checked}
                                disabled={!!reason}
                                aria-label={reason ? `${label}（${reason}）` : label}
                                onCheckedChange={c =>
                                  field.onChange(
                                    c
                                      ? [...(field.value || []), v]
                                      : (field.value || []).filter(x => x !== v),
                                  )
                                }
                              />
                              <span>{label}</span>
                            </label>
                          )
                        })}
                      </div>
                      {/* 禁用原因直接显示，不只靠 tooltip */}
                      {Object.entries(disabledReasons).length > 0 && (
                        <ul className="text-muted-foreground mt-2 space-y-0.5 text-xs">
                          {Object.entries(disabledReasons).map(([key, reason]) => (
                            <li key={key} className="flex items-start gap-1">
                              <AlertTriangle className="mt-0.5 h-3 w-3 shrink-0" />
                              <span>
                                「{noteFormats.find(f => f.value === key)?.label}」{reason}
                              </span>
                            </li>
                          ))}
                        </ul>
                      )}
                      <p className="text-muted-foreground mt-2 text-xs leading-relaxed">
                        「原片截图」把关键画面插进正文，教程、演示类更有用；张数随笔记类型与深度自动控制（精简档不插图）。
                        「视频理解」是把抽帧拼图交给模型辅助总结，两者互不依赖。
                      </p>
                      <FormMessage />
                    </FormItem>
                  )}
                />
              </section>

              {/* 4. 高级选项（默认折叠） */}
              <section className="border-input overflow-hidden rounded-lg border">
                <button
                  type="button"
                  onClick={() => setShowAdvanced(v => !v)}
                  aria-expanded={showAdvanced}
                  aria-controls="advanced-options"
                  className="hover:bg-accent/60 flex w-full items-center justify-between gap-2 px-3 py-2 text-left focus-visible:ring-ring/50 focus-visible:ring-[3px] focus-visible:outline-none"
                >
                  <span className="text-sm font-medium">高级选项</span>
                  <span className="text-muted-foreground flex items-center gap-1 text-xs">
                    {showAdvanced ? '收起' : '视频理解、备注'}
                    <ChevronDown
                      className={cn('h-4 w-4 transition-transform', showAdvanced && 'rotate-180')}
                    />
                  </span>
                </button>

                {showAdvanced && (
                  <div id="advanced-options" className="border-border space-y-4 border-t px-3 py-3">
                    {/* 视频理解 */}
                    <FormField
                      control={form.control}
                      name="video_understanding"
                      render={() => (
                        <FormItem>
                          <div className="flex items-start justify-between gap-3">
                            <div className="min-w-0">
                              <p className="text-sm">视频理解</p>
                              <p className="text-muted-foreground text-xs leading-relaxed">
                                {isAudioPlatform
                                  ? '小宇宙是纯音频内容，没有画面可供分析'
                                  : '把整段视频的抽帧拼图交给多模态模型，用于画面辅助总结；与「原片截图」互不依赖，需要支持图片的模型'}
                              </p>
                            </div>
                            <Checkbox
                              checked={!!videoUnderstandingEnabled && !isAudioPlatform}
                              disabled={isAudioPlatform}
                              onCheckedChange={c => handleVideoUnderstandingChange(!!c)}
                              aria-label="启用视频理解"
                            />
                          </div>
                          <FormMessage />
                        </FormItem>
                      )}
                    />

                    {/* 视频理解参数：开启后才显示 */}
                    {videoUnderstandingEnabled && (
                      <div className="grid grid-cols-2 gap-3">
                        <FormField
                          control={form.control}
                          name="video_interval"
                          render={({ field }) => (
                            <FormItem>
                              <p className="mb-1 text-xs">采样间隔（秒）</p>
                              <Input
                                type="number"
                                min={1}
                                max={30}
                                aria-label="视频采样间隔秒数"
                                {...field}
                              />
                              <FormMessage />
                            </FormItem>
                          )}
                        />
                        <FormField
                          control={form.control}
                          name="grid_size"
                          render={({ field }) => (
                            <FormItem>
                              <p className="mb-1 text-xs">拼图尺寸（列 × 行）</p>
                              <div className="flex items-center gap-2">
                                <Input
                                  type="number"
                                  min={1}
                                  max={10}
                                  aria-label="拼图列数"
                                  value={field.value?.[0] ?? 2}
                                  onChange={e =>
                                    field.onChange([+e.target.value, field.value?.[1] ?? 2])
                                  }
                                  className="w-full"
                                />
                                <span className="text-muted-foreground text-xs">×</span>
                                <Input
                                  type="number"
                                  min={1}
                                  max={10}
                                  aria-label="拼图行数"
                                  value={field.value?.[1] ?? 2}
                                  onChange={e =>
                                    field.onChange([field.value?.[0] ?? 2, +e.target.value])
                                  }
                                  className="w-full"
                                />
                              </div>
                              <FormMessage />
                            </FormItem>
                          )}
                        />
                      </div>
                    )}

                    {/* 转写策略：与工作台共用同一个组件，选项/默认值保持一致 */}
                    <div className="border-t border-border pt-3">
                      <TranscribeOptions
                        value={transcribeValue}
                        disabled={!!currentTaskId}
                        onChange={next => {
                          form.setValue('transcriber_type', next.transcriber_type)
                          form.setValue('whisper_model_size', next.whisper_model_size)
                          form.setValue('whisper_device', next.whisper_device)
                          form.setValue('language', next.language)
                        }}
                      />
                    </div>

                    {/* 备注 */}
                    <FormField
                      control={form.control}
                      name="extras"
                      render={({ field }) => (
                        <FormItem>
                          <p className="mb-1 text-xs">备注</p>
                          <Textarea
                            placeholder="会追加到 Prompt 末尾，例如：笔记需要罗列出 xxx 关键点"
                            aria-label="生成备注"
                            {...field}
                          />
                          <FormMessage />
                        </FormItem>
                      )}
                    />
                  </div>
                )}
              </section>
            </div>
          </ScrollArea>

          {/* 底部固定操作条：小屏给右下角悬浮任务坞留出空间，避免挡住主按钮 */}
          <div className="bg-background shrink-0 space-y-2 border-t border-border px-4 pt-3 pb-14 sm:pb-3">
            {!canSubmit && (
              <p className="text-muted-foreground text-xs" aria-live="polite">
                暂不可生成：{blockers.join('；')}
              </p>
            )}
            {canSubmit && hasModel && (
              <p className="text-muted-foreground truncate text-xs">
                {effectiveModelName ? `模型 ${effectiveModelName}` : '默认模型'}
                {` · ${noteStyleTypeLabel(noteStyleTypeValue)} · ${noteDepthLabel(noteDepthValue)}（${noteDepthRange(noteDepthValue)}）`}
                {formatValue.length > 0 ? ` · 含 ${formatValue.length} 个元素` : ''}
              </p>
            )}
            <div className="flex gap-2">
              <Button
                type="submit"
                className={cn('h-9', currentTaskId ? 'flex-1' : 'w-full')}
                disabled={!canSubmit}
                aria-label={ctaLabel}
                title={canSubmit ? ctaLabel : blockers.join('；')}
              >
                {generating && <Loader2 className="h-4 w-4 animate-spin" />}
                {ctaLabel}
              </Button>
              {!!currentTaskId && (
                <Button
                  type="button"
                  variant="outline"
                  className="h-9 shrink-0"
                  onClick={handleCreateNew}
                  aria-label="新建笔记，清空当前表单"
                >
                  <Plus className="h-4 w-4" />
                  新建笔记
                </Button>
              )}
            </div>
          </div>
        </form>
      </Form>
    </div>
  )
}

export default NoteForm
