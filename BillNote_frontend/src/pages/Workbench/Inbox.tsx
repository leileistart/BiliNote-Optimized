import { FC, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import {
  ArrowRight,
  BookOpen,
  ChevronDown,
  Inbox as InboxIcon,
  Link2,
  Loader2,
  Newspaper,
  RotateCcw,
  Sparkles,
  UploadCloud,
} from 'lucide-react'
import toast from 'react-hot-toast'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { uploadFile } from '@/services/upload'
import { useModelStore } from '@/store/modelStore'
import { useWorkspaceStore } from '@/store/workspaceStore'
import { useWorkspacePolling } from '@/hooks/useWorkspace'
import { detectPlatform, formatDateTime, isActiveGroup, stageLabel } from '@/lib/workspace'
import { videoPlatforms } from '@/constant/note'
import { PageShell, PlatformBadge, ProgressBar, SectionTitle } from './components/shared'
import TranscribeOptions, {
  DEFAULT_TRANSCRIBE_OPTIONS,
  type TranscribeOptionsValue,
} from '@/components/TranscribeOptions'

type ComposerMode = 'link' | 'upload'

const InboxPage: FC = () => {
  const navigate = useNavigate()
  const [mode, setMode] = useState<ComposerMode>('link')
  const [url, setUrl] = useState('')
  const [platform, setPlatform] = useState('bilibili')
  const [submitting, setSubmitting] = useState(false)
  const [uploading, setUploading] = useState(false)
  const [lastTaskId, setLastTaskId] = useState<string | null>(null)
  const [showAdvanced, setShowAdvanced] = useState(false)
  // 与生成页共用 DEFAULT_TRANSCRIBE_OPTIONS：默认跟随全局，不会静默改写用户设置
  const [transcribe, setTranscribe] = useState<TranscribeOptionsValue>(DEFAULT_TRANSCRIBE_OPTIONS)
  const fileInputRef = useRef<HTMLInputElement>(null)

  const tasks = useWorkspaceStore(state => state.tasks)
  const documents = useWorkspaceStore(state => state.documents)
  const documentsTotal = useWorkspaceStore(state => state.documentsTotal)
  const tasksLoading = useWorkspaceStore(state => state.tasksLoading)
  const taskError = useWorkspaceStore(state => state.taskError)
  const refreshTasks = useWorkspaceStore(state => state.refreshTasks)
  const submitToInbox = useWorkspaceStore(state => state.submitToInbox)
  const retryTask = useWorkspaceStore(state => state.retryTask)

  const modelList = useModelStore(state => state.modelList)
  const loadEnabledModels = useModelStore(state => state.loadEnabledModels)

  useWorkspacePolling(3000)

  useEffect(() => {
    loadEnabledModels()
    refreshTasks({ page: 1, pageSize: 50, keyword: undefined, platform: undefined, status: undefined })
  }, [loadEnabledModels, refreshTasks])

  const defaultModel = useMemo(() => {
    if (modelList.length === 0) return null
    try {
      const raw = localStorage.getItem('bilinote-default-model')
      if (raw) {
        const saved = JSON.parse(raw) as { model_name?: string; provider_id?: string }
        const matched = modelList.find(
          m => m.model_name === saved.model_name && m.provider_id === saved.provider_id,
        )
        if (matched) return matched
      }
    } catch {
      /* ignore */
    }
    return modelList[0]
  }, [modelList])

  const activeTasks = useMemo(
    () => tasks.filter(task => isActiveGroup(task.group)).slice(0, 6),
    [tasks],
  )
  const failedTasks = useMemo(() => tasks.filter(task => task.group === 'failed').slice(0, 6), [tasks])

  // 最近成果：工作台首屏直接能看到「刚加工出来的笔记」，而不是只有任务列表
  const recentDocuments = useMemo(
    () =>
      [...documents]
        .sort((a, b) => new Date(b.createdAt).getTime() - new Date(a.createdAt).getTime())
        .slice(0, 4),
    [documents],
  )

  const handleUrlChange = (value: string) => {
    setUrl(value)
    const detected = detectPlatform(value)
    if (detected) setPlatform(detected)
  }

  const handleUpload = async (file: File) => {
    setUploading(true)
    try {
      const formData = new FormData()
      formData.append('file', file)
      const data: any = await uploadFile(formData)
      const uploadedUrl = data?.url
      if (!uploadedUrl) throw new Error('上传结果缺少文件地址')
      setUrl(uploadedUrl)
      setPlatform('local')
      setMode('link')
      toast.success('视频已上传，确认后加入队列')
    } catch (error: any) {
      toast.error(error?.msg || error?.message || '上传失败，请重试')
    } finally {
      setUploading(false)
    }
  }

  const handleSubmit = async () => {
    const value = url.trim()
    if (!value) {
      toast.error(mode === 'upload' ? '请先选择本地视频' : '请先粘贴视频链接')
      return
    }
    if (!defaultModel) {
      toast.error('还没有可用模型，请先到「设置 → AI 模型」添加')
      return
    }
    setSubmitting(true)
    try {
      const taskId = await submitToInbox({ videoUrl: value, platform, transcribe })
      setLastTaskId(taskId)
      setUrl('')
      await refreshTasks({ page: 1 })
    } catch (error: any) {
      if (error?.data?.reason === 'transcriber_model_not_ready') {
        const downloading = error?.data?.downloading
        toast.error(
          downloading ? '转写模型正在下载中，请稍候再提交' : '转写模型尚未下载，请先到「音频转写配置」下载',
        )
        if (!downloading) navigate('/settings/transcriber')
      } else {
        toast.error(error?.msg || error?.message || '提交失败，请重试')
      }
    } finally {
      setSubmitting(false)
    }
  }

  const transcribeSummary = [
    transcribe.transcriber_type || '跟随全局引擎',
    transcribe.whisper_model_size || null,
    transcribe.whisper_device === 'cuda'
      ? 'GPU'
      : transcribe.whisper_device === 'cpu'
        ? 'CPU'
        : null,
    transcribe.language !== 'auto' ? transcribe.language : null,
  ]
    .filter(Boolean)
    .join(' · ')

  return (
    <PageShell
      title="工作台首页"
      description="贴一条链接，剩下的交给流水线：下载 → 转写 → 总结 → 出稿。完成后笔记自动进笔记库。"
      actions={
        <Button variant="outline" size="sm" onClick={() => refreshTasks({ page: 1 })} disabled={tasksLoading}>
          {tasksLoading ? <Loader2 className="h-4 w-4 animate-spin" /> : null}
          刷新
        </Button>
      }
    >
      <div className="mx-auto w-full max-w-5xl space-y-6">
        {/* 1. 生成入口：首屏权重最高 */}
        <section className="bg-card rounded-xl border border-border p-4 shadow-sm sm:p-5">
          <div className="mb-3 flex items-start gap-3">
            <div className="bg-primary-light text-primary flex h-9 w-9 shrink-0 items-center justify-center rounded-lg">
              <Sparkles className="h-4 w-4" />
            </div>
            <div>
              <h2 className="text-sm font-semibold">把一条链接，变成一篇能用的笔记</h2>
              <p className="text-muted-foreground mt-0.5 text-xs">
                平台会按链接自动识别，也可以上传本地视频；默认用全局默认模型和精简深度。
              </p>
            </div>
          </div>

          <div className="bg-muted mb-4 inline-flex rounded-lg p-0.5">
            {[
              { key: 'link' as const, label: '粘贴链接', icon: <Link2 className="h-3.5 w-3.5" /> },
              { key: 'upload' as const, label: '上传视频', icon: <UploadCloud className="h-3.5 w-3.5" /> },
            ].map(tab => (
              <button
                key={tab.key}
                type="button"
                onClick={() => setMode(tab.key)}
                className={`flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs transition-colors ${
                  mode === tab.key
                    ? 'bg-background text-foreground shadow-xs'
                    : 'text-muted-foreground hover:text-foreground'
                }`}
              >
                {tab.icon}
                {tab.label}
              </button>
            ))}
          </div>

          {mode === 'link' ? (
            <div className="flex flex-col gap-2 sm:flex-row">
              <Select value={platform} onValueChange={setPlatform}>
                <SelectTrigger className="w-full sm:w-32">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {videoPlatforms.map(p => (
                    <SelectItem key={p.value} value={p.value}>
                      {p.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              <Input
                value={url}
                onChange={e => handleUrlChange(e.target.value)}
                onKeyDown={e => {
                  if (e.key === 'Enter') handleSubmit()
                }}
                placeholder={
                  platform === 'local'
                    ? '本地视频路径或上一步上传得到的地址'
                    : '粘贴 B 站 / YouTube / 抖音 / 快手链接'
                }
                className="flex-1"
              />
            </div>
          ) : (
            <div
              className="hover:border-primary flex h-32 cursor-pointer flex-col items-center justify-center gap-2 rounded-lg border-2 border-dashed border-border transition-colors"
              onClick={() => fileInputRef.current?.click()}
              onDragOver={e => {
                e.preventDefault()
                e.stopPropagation()
              }}
              onDrop={e => {
                e.preventDefault()
                const file = e.dataTransfer.files?.[0]
                if (file) handleUpload(file)
              }}
            >
              {uploading ? (
                <>
                  <Loader2 className="text-primary h-5 w-5 animate-spin" />
                  <p className="text-muted-foreground text-xs">上传中，请稍候…</p>
                </>
              ) : (
                <>
                  <UploadCloud className="text-muted-foreground h-6 w-6" />
                  <p className="text-sm">拖拽视频到这里，或点击选择文件</p>
                  <p className="text-muted-foreground text-xs">上传完成后会自动切回链接模式</p>
                </>
              )}
              <input
                ref={fileInputRef}
                type="file"
                accept="video/*"
                className="hidden"
                onChange={e => {
                  const file = e.target.files?.[0]
                  if (file) handleUpload(file)
                  e.target.value = ''
                }}
              />
            </div>
          )}

          {/* 高级选项：转写策略与生成页共用同一个组件，不再只有「默认」一项 */}
          <div className="border-input mt-3 overflow-hidden rounded-lg border">
            <button
              type="button"
              onClick={() => setShowAdvanced(v => !v)}
              aria-expanded={showAdvanced}
              aria-controls="workbench-advanced-options"
              className="hover:bg-accent/60 flex w-full items-center justify-between gap-2 px-3 py-2 text-left focus-visible:ring-ring/50 focus-visible:ring-[3px] focus-visible:outline-none"
            >
              <span className="text-sm font-medium">高级选项</span>
              <span className="text-muted-foreground flex items-center gap-1 text-xs">
                {showAdvanced ? '收起' : `转写：${transcribeSummary}`}
                <ChevronDown
                  className={`h-4 w-4 transition-transform ${showAdvanced ? 'rotate-180' : ''}`}
                />
              </span>
            </button>
            {showAdvanced && (
              <div
                id="workbench-advanced-options"
                className="border-border border-t px-3 py-3"
              >
                <TranscribeOptions value={transcribe} onChange={setTranscribe} />
              </div>
            )}
          </div>

          <div className="mt-4 flex flex-col gap-2 border-t border-border pt-3 sm:flex-row sm:items-center sm:justify-between">
            <div className="text-muted-foreground space-y-0.5 text-xs">
              <p>
                默认策略：精简笔记 · 转写 {transcribeSummary}
                {defaultModel ? ` · 模型 ${defaultModel.model_name}` : ''}
              </p>
              {defaultModel ? (
                <button
                  type="button"
                  className="text-primary text-xs underline underline-offset-4"
                  onClick={() => navigate('/settings/model')}
                >
                  更换默认模型
                </button>
              ) : (
                <button
                  type="button"
                  className="text-amber-600 text-xs underline underline-offset-4 dark:text-amber-400"
                  onClick={() => navigate('/settings/model')}
                >
                  还没有可用模型，去添加
                </button>
              )}
            </div>
            <Button onClick={handleSubmit} disabled={submitting || uploading}>
              {submitting && <Loader2 className="h-4 w-4 animate-spin" />}
              开始生成笔记
            </Button>
          </div>

          {lastTaskId && (
            <div className="mt-3 flex flex-wrap items-center gap-2 rounded-md border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-200">
              <span className="flex-1">
                已加入队列，正在处理。右下角「任务坞」可以随时看进度，不用守着这一页。
              </span>
              <button
                type="button"
                className="inline-flex items-center gap-1 underline underline-offset-4"
                onClick={() => navigate('/queue')}
              >
                查看处理队列
                <ArrowRight className="h-3 w-3" />
              </button>
            </div>
          )}

          {taskError && !tasks.length && (
            <p className="text-muted-foreground mt-3 text-xs">{taskError}</p>
          )}
        </section>

        {/* 进行中：与任务坞 / 历史列表同一套阶段文案 */}
        <section>
          <SectionTitle
            title="进行中"
            count={activeTasks.length}
            right={
              <button
                type="button"
                className="text-muted-foreground hover:text-foreground text-xs"
                onClick={() => navigate('/queue')}
              >
                全部队列
              </button>
            }
          />
          {activeTasks.length === 0 ? (
            <div className="text-muted-foreground rounded-lg border border-dashed border-border px-4 py-6 text-center text-xs">
              现在没有正在跑的任务。贴一条链接，工作台会自动排队并在这里显示阶段和进度。
            </div>
          ) : (
            <div className="space-y-2">
              {activeTasks.map(task => {
                const stageText = stageLabel(task.status, task.sub) || task.stage || '处理中'
                const showProgress =
                  typeof task.progress === 'number' && !stageText.includes('%')
                return (
                  <div
                    key={task.id}
                    className="bg-card hover:bg-accent/40 cursor-pointer rounded-lg border border-border p-3 transition-colors"
                    onClick={() => navigate('/queue')}
                  >
                    <div className="flex items-center gap-2">
                      <PlatformBadge platform={task.platform} />
                      <span className="min-w-0 flex-1 truncate text-sm">{task.title}</span>
                      <span className="text-muted-foreground shrink-0 text-[11px] tabular-nums">
                        {stageText}
                        {showProgress ? ` · ${task.progress}%` : ''}
                      </span>
                    </div>
                    <ProgressBar className="mt-2" value={task.progress} />
                  </div>
                )
              })}
            </div>
          )}
        </section>

        {/* 需要处理：失败任务，直接给重试与日志入口 */}
        <section>
          <SectionTitle title="需要处理" count={failedTasks.length} />
          {failedTasks.length === 0 ? (
            <div className="text-muted-foreground rounded-lg border border-dashed border-border px-4 py-6 text-center text-xs">
              没有失败的任务。真失败时，这里会写清「卡在哪一步、为什么」，并给出一键重试。
            </div>
          ) : (
            <div className="space-y-2">
              {failedTasks.map(task => (
                <div key={task.id} className="bg-card rounded-lg border border-border p-3">
                  <div className="flex items-center gap-2">
                    <PlatformBadge platform={task.platform} />
                    <span className="min-w-0 flex-1 truncate text-sm">{task.title}</span>
                    <span className="text-muted-foreground shrink-0 text-[11px]">
                      {formatDateTime(task.updatedAt || task.createdAt)}
                    </span>
                  </div>
                  <p className="mt-1 line-clamp-2 text-xs text-red-600 dark:text-red-400">
                    {task.errorTitle || '生成失败'}
                    {task.errorDetail ? `：${task.errorDetail}` : ''}
                  </p>
                  <div className="mt-2 flex items-center gap-2">
                    <Button size="sm" variant="outline" onClick={() => retryTask(task.id)}>
                      <RotateCcw className="h-3.5 w-3.5" />
                      重试
                    </Button>
                    <button
                      type="button"
                      className="text-muted-foreground hover:text-foreground text-xs"
                      onClick={() => navigate('/queue')}
                    >
                      查看失败卡与日志
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>

        {/* 最近成果：加工出来的笔记，直接可读 */}
        <section>
          <SectionTitle
            title="最近生成"
            count={documentsTotal || undefined}
            right={
              <button
                type="button"
                className="text-muted-foreground hover:text-foreground text-xs"
                onClick={() => navigate('/library')}
              >
                打开笔记库
              </button>
            }
          />
          {recentDocuments.length === 0 ? (
            <div className="text-muted-foreground flex flex-col items-center gap-2 rounded-lg border border-dashed border-border px-4 py-6 text-center text-xs">
              <BookOpen className="h-4 w-4" />
              <p>笔记库还是空的。用上面的输入框提交第一条，生成完成后会自动出现在这里。</p>
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              {recentDocuments.map(doc => (
                <button
                  key={doc.id}
                  type="button"
                  onClick={() => navigate(`/library/${doc.id}`)}
                  className="bg-card hover:border-primary/40 hover:bg-accent/30 flex min-w-0 items-start gap-2 rounded-lg border border-border p-3 text-left transition-colors"
                >
                  <div className="min-w-0 flex-1">
                    <p className="line-clamp-1 text-sm font-medium">{doc.title}</p>
                    <p className="text-muted-foreground mt-0.5 line-clamp-2 text-xs">
                      {doc.summary || '暂无摘要'}
                    </p>
                  </div>
                  <span className="text-muted-foreground shrink-0 text-[11px]">
                    {formatDateTime(doc.createdAt)}
                  </span>
                </button>
              ))}
            </div>
          )}
        </section>

        {/* 知识库 / 简报：把「加工完的笔记」继续用起来 */}
        <section className="grid grid-cols-1 gap-2 sm:grid-cols-2">
          <button
            type="button"
            onClick={() => navigate('/settings/knowledge')}
            className="bg-card hover:border-primary/40 flex items-center gap-3 rounded-lg border border-border p-3 text-left transition-colors"
          >
            <div className="bg-primary-light text-primary flex h-9 w-9 shrink-0 items-center justify-center rounded-lg">
              <BookOpen className="h-4 w-4" />
            </div>
            <div className="min-w-0 flex-1">
              <p className="text-sm font-medium">知识库</p>
              <p className="text-muted-foreground text-xs">导出到 Obsidian，查看每次导出记录</p>
            </div>
            <ArrowRight className="text-muted-foreground h-4 w-4 shrink-0" />
          </button>
          <button
            type="button"
            onClick={() => navigate('/briefing', { state: { from: '/inbox' } })}
            className="bg-card hover:border-primary/40 flex items-center gap-3 rounded-lg border border-border p-3 text-left transition-colors"
          >
            <div className="bg-primary-light text-primary flex h-9 w-9 shrink-0 items-center justify-center rounded-lg">
              <Newspaper className="h-4 w-4" />
            </div>
            <div className="min-w-0 flex-1">
              <p className="text-sm font-medium">每日简报</p>
              <p className="text-muted-foreground text-xs">把最近生成的笔记汇总成一页回顾</p>
            </div>
            <ArrowRight className="text-muted-foreground h-4 w-4 shrink-0" />
          </button>
        </section>

        <div className="text-muted-foreground flex items-center justify-center gap-1 pb-2 text-[11px]">
          <InboxIcon className="h-3 w-3" />
          提交后自动走「下载 → 转写 → 总结 → 出稿」，可随时在右下角任务坞查看进度
        </div>
      </div>
    </PageShell>
  )
}

export default InboxPage
