import { useState, useEffect, useRef, useMemo, useCallback, memo, FC } from 'react'
import ReactMarkdown from 'react-markdown'
import { ArrowRight } from 'lucide-react'
import toast from 'react-hot-toast'
import Error from '@/components/Lottie/error.tsx'
import Idle from '@/components/Lottie/Idle.tsx'
import TaskProgress from '@/pages/HomePage/components/TaskProgress.tsx'
import gfm from 'remark-gfm'
import remarkMath from 'remark-math'
import rehypeKatex from 'rehype-katex'
import rehypeSlug from 'rehype-slug'
import 'katex/dist/katex.min.css'
import { useTaskStore } from '@/store/taskStore'
import { exportNoteToVault } from '@/services/knowledge'
import { retryVerbatim } from '@/services/note'
import { MarkdownHeader } from '@/pages/HomePage/components/MarkdownHeader.tsx'
import TranscriptViewer from '@/pages/HomePage/components/transcriptViewer.tsx'
import MarkmapEditor from '@/pages/HomePage/components/MarkmapComponent.tsx'
import ChatPanel from '@/pages/HomePage/components/ChatPanel.tsx'
import VideoBanner from '@/pages/HomePage/components/VideoBanner.tsx'
import NoteCompletionBar from '@/components/NoteCompletionBar'
import VerbatimNotice from '@/components/VerbatimNotice'
import { verbatimFailureCopy, verbatimRetryFailureCopy } from '@/lib/verbatim'
import { NoteTocAside, NoteTocDrawer, type TocItem } from './note-reading/NoteToc'
import NoteLightbox from './note-reading/NoteLightbox'
import { useIsDark } from '@/hooks/useTheme'
import {
  buildImageGallery,
  prepareNoteMarkdown,
  type NoteImageItem,
} from './note-reading/reading'
import { createMarkdownComponents, remarkOriginTimestamp } from './note-reading/markdown'
import type { NoteViewTask, VerbatimNote } from '@/types/workspace'
import { safeFileName } from '@/lib/utils'

interface VersionNote {
  ver_id: string
  content: string
  style: string
  note_style_type?: string
  note_depth?: string
  model_name: string
  created_at?: string
}

interface MarkdownViewerProps {
  content?: string | VersionNote[]
  status: 'idle' | 'loading' | 'success' | 'failed'
  /** 传入时展示外部任务/文档（笔记库详情页），不传则沿用生成页的当前任务 */
  task?: NoteViewTask
  /** 笔记库文档 id：加入知识库按文档导出（缺省用任务 id） */
  documentId?: string
}

const remarkPlugins = [gfm, remarkMath, remarkOriginTimestamp]
const rehypePlugins = [rehypeKatex, rehypeSlug]

/** 目录侧栏出现的容器宽度阈值：再窄就退化成抽屉，避免挤压正文。 */
const TOC_MIN_WIDTH = 760
/** 侧栏与正文并排的最小视口：小屏上下叠放会互相挤，改成切换展示。 */
const SIDE_PANEL_QUERY = '(min-width: 1024px)'

const MarkdownViewer: FC<MarkdownViewerProps> = memo(({ status, task, documentId }) => {
  const [currentVerId, setCurrentVerId] = useState<string>('')
  const [selectedContent, setSelectedContent] = useState<string>('')
  const [modelName, setModelName] = useState<string>('')
  const [noteStyleType, setNoteStyleType] = useState<string>('')
  const [noteDepth, setNoteDepth] = useState<string>('')
  const [legacyStyle, setLegacyStyle] = useState<string>('')
  const [createTime, setCreateTime] = useState<string>('')
  const [showTranscribe, setShowTranscribe] = useState(false)
  const [showChat, setShowChat] = useState<false | 'half' | 'full'>(false)
  const [viewMode, setViewMode] = useState<'map' | 'preview'>('preview')
  const [addingToKnowledge, setAddingToKnowledge] = useState(false)
  /** 总结 / 书面原文切换；两种视图共用同一套正文排版 */
  const [viewTab, setViewTab] = useState<'summary' | 'verbatim'>('summary')
  const [verbatimOverride, setVerbatimOverride] = useState<VerbatimNote | null>(null)
  const [retryingVerbatim, setRetryingVerbatim] = useState(false)

  const [toc, setToc] = useState<TocItem[]>([])
  const [activeId, setActiveId] = useState('')
  const [tocDrawerOpen, setTocDrawerOpen] = useState(false)
  const [showTocAside, setShowTocAside] = useState(false)
  const [isWide, setIsWide] = useState(
    () => typeof window === 'undefined' || window.matchMedia(SIDE_PANEL_QUERY).matches,
  )
  const isDark = useIsDark()
  const [lightbox, setLightbox] = useState<{ items: NoteImageItem[]; index: number } | null>(null)

  const scrollRef = useRef<HTMLDivElement>(null)
  const proseRef = useRef<HTMLDivElement>(null)
  const layoutRef = useRef<HTMLDivElement>(null)

  // 确保baseURL没有尾部斜杠
  const baseURL = (String(import.meta.env.VITE_API_BASE_URL || '').replace('/api', '') || '').replace(/\/$/, '')
  const storeTask = useTaskStore(state => state.getCurrentTask())
  const updateTaskContent = useTaskStore(state => state.updateTaskContent)
  const currentTask = task || storeTask
  const taskStatus = currentTask?.status || 'PENDING'
  const isMultiVersion = Array.isArray(currentTask?.markdown)

  const verbatim = verbatimOverride || currentTask?.verbatim || null
  const verbatimStatus = verbatim?.status || ''
  /** 后端对超 20 万字符的原文只保留 file，不在响应体里内联 markdown */
  const verbatimOmitted = Boolean(verbatim?.markdown_omitted)
  const generating = status === 'loading'
  const verbatimMarkdown = viewTab === 'verbatim' ? String(verbatim?.markdown || '') : ''
  const displayContent = viewTab === 'verbatim' ? verbatimMarkdown : selectedContent

  const preparedContent = useMemo(() => prepareNoteMarkdown(displayContent), [displayContent])
  const gallery = useMemo(() => buildImageGallery(preparedContent, baseURL), [preparedContent, baseURL])

  const openImage = useCallback(
    (src: string) => {
      const idx = gallery.findIndex(item => item.src === src)
      if (idx >= 0) {
        setLightbox({ items: gallery, index: idx })
      } else {
        setLightbox({ items: [{ src, alt: '笔记截图' }], index: 0 })
      }
    },
    [gallery],
  )

  // 侧栏与正文是否并排（平板/手机改成单栏切换，避免正文被压窄）
  useEffect(() => {
    const mql = window.matchMedia(SIDE_PANEL_QUERY)
    const onChange = () => setIsWide(mql.matches)
    mql.addEventListener('change', onChange)
    return () => mql.removeEventListener('change', onChange)
  }, [])

  // 阅读容器够宽才常驻目录，否则收进抽屉
  useEffect(() => {
    const el = layoutRef.current
    if (!el || typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(entries => {
      const width = entries[0]?.contentRect.width || 0
      setShowTocAside(width >= TOC_MIN_WIDTH)
    })
    observer.observe(el)
    return () => observer.disconnect()
  }, [])

  // 缓存 ReactMarkdown components，主题或图片回调变化时才重建
  const markdownComponents = useMemo(
    () => createMarkdownComponents({ baseUrl: baseURL, dark: isDark, onOpenImage: openImage }),
    [baseURL, isDark, openImage],
  )

  useEffect(() => {
    // 生成中 / 失败 / 无原文时才退回总结；「原文只存文件」不算没原文，保留 tab 给说明面板
    if (viewTab === 'verbatim' && !verbatimMarkdown && !verbatimOmitted) setViewTab('summary')
  }, [viewTab, verbatimMarkdown, verbatimOmitted])

  // 多版本内容处理
  useEffect(() => {
    if (!currentTask) return

    if (!isMultiVersion) {
      setCurrentVerId('') // 清空旧版本 ID
      setModelName(currentTask.formData.model_name)
      setNoteStyleType(currentTask.formData.note_style_type || '')
      setNoteDepth(currentTask.formData.note_depth || '')
      setLegacyStyle(currentTask.formData.style || '')
      setCreateTime(currentTask.createdAt)
      setSelectedContent(typeof currentTask.markdown === 'string' ? currentTask.markdown : '')
    } else {
      const latestVersion = [...currentTask.markdown].sort(
        (a, b) => new Date(b.created_at).getTime() - new Date(a.created_at).getTime()
      )[0]

      if (latestVersion) {
        setCurrentVerId(latestVersion.ver_id)
      }
    }
  }, [currentTask?.id, taskStatus])

  useEffect(() => {
    if (!currentTask || !isMultiVersion) return

    const currentVer = currentTask.markdown.find(v => v.ver_id === currentVerId)
    if (currentVer) {
      setModelName(currentVer.model_name)
      setNoteStyleType(currentVer.note_style_type || '')
      setNoteDepth(currentVer.note_depth || '')
      setLegacyStyle(currentVer.style || '')
      setCreateTime(currentVer.created_at || '')
      setSelectedContent(currentVer.content)
    }
  }, [currentVerId, currentTask?.id])

  /** 从渲染后的 DOM 取标题：id 由 rehype-slug 生成，永远不会和目录对不上。 */
  const collectToc = useCallback(() => {
    const root = proseRef.current
    if (!root) return
    const nodes = Array.from(root.querySelectorAll<HTMLElement>('h1, h2, h3'))
    const items = nodes
      .map(node => ({
        id: node.id,
        text: (node.textContent || '').trim(),
        level: Number(node.tagName.slice(1)),
      }))
      .filter(item => item.id && item.text)
    // 内容没变时复用旧数组，避免 toc 引用变化触发滚动监听重建 → 无限 setState
    setToc(prev =>
      prev.length === items.length &&
      prev.every((item, index) =>
        item.id === items[index].id &&
        item.text === items[index].text &&
        item.level === items[index].level
      )
        ? prev
        : items
    )
  }, [])

  const updateActiveHeading = useCallback(() => {
    const scroller = scrollRef.current
    const root = proseRef.current
    if (!scroller || !root) return
    const threshold = scroller.getBoundingClientRect().top + 88
    let current = ''
    for (const item of toc) {
      const el = root.querySelector<HTMLElement>(`[id="${CSS.escape(item.id)}"]`)
      if (!el) continue
      if (el.getBoundingClientRect().top <= threshold) current = item.id
      else break
    }
    setActiveId(current || toc[0]?.id || '')
  }, [toc])

  useEffect(() => {
    if (viewMode !== 'preview' || !displayContent) {
      setToc([])
      setActiveId('')
      return
    }
    collectToc()
    // 首次渲染后标题 id 才落进 DOM，下一帧再取一次兜底
    const raf = requestAnimationFrame(() => collectToc())
    return () => cancelAnimationFrame(raf)
  }, [displayContent, viewMode, collectToc])

  useEffect(() => {
    updateActiveHeading()
  }, [toc, updateActiveHeading])

  // 切换笔记 / 视图时收起上一页留下的灯箱和目录抽屉
  useEffect(() => {
    setLightbox(null)
    setTocDrawerOpen(false)
  }, [displayContent])

  useEffect(() => {
    const scroller = scrollRef.current
    if (!scroller || toc.length === 0) return
    let raf = 0
    const onScroll = () => {
      if (raf) return
      raf = requestAnimationFrame(() => {
        raf = 0
        updateActiveHeading()
      })
    }
    scroller.addEventListener('scroll', onScroll, { passive: true })
    window.addEventListener('resize', onScroll)
    updateActiveHeading()
    return () => {
      scroller.removeEventListener('scroll', onScroll)
      window.removeEventListener('resize', onScroll)
      if (raf) cancelAnimationFrame(raf)
    }
  }, [toc, updateActiveHeading])

  const handleSelectHeading = useCallback(
    (id: string) => {
      const scroller = scrollRef.current
      const el = proseRef.current?.querySelector<HTMLElement>(`[id="${CSS.escape(id)}"]`)
      if (!scroller || !el) return
      const top = el.getBoundingClientRect().top - scroller.getBoundingClientRect().top + scroller.scrollTop - 12
      scroller.scrollTo({ top: Math.max(0, top), behavior: 'smooth' })
      setActiveId(id)
    },
    [],
  )

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(displayContent)
      toast.success(viewTab === 'verbatim' ? '已复制书面原文' : '已复制 Markdown')
    } catch {
      toast.error('复制失败')
    }
  }

  const handleDownload = () => {
    // 标题里可能有 / \ : * ? " < > |，直接拼进 a[download] 会被截断或落成非法路径
    const name = safeFileName(currentTask?.audioMeta.title, 'note')
    const suffix = viewTab === 'verbatim' ? '-原文' : '-笔记'
    const blob = new Blob([displayContent], { type: 'text/markdown;charset=utf-8' })
    const link = document.createElement('a')
    link.href = URL.createObjectURL(blob)
    link.download = `${name}${suffix}.md`
    document.body.appendChild(link)
    link.click()
    document.body.removeChild(link)
    // 等下载真正开始后再释放，避免部分浏览器拿到空文件
    setTimeout(() => URL.revokeObjectURL(link.href), 1000)
  }

  const handleViewTabChange = useCallback(
    (tab: 'summary' | 'verbatim') => {
      setViewTab(tab)
      if (tab === 'verbatim' && viewMode === 'map') setViewMode('preview')
    },
    [viewMode],
  )

  const handleRetryVerbatim = async () => {
    const taskId = currentTask?.id || documentId
    if (!taskId || retryingVerbatim) return
    setRetryingVerbatim(true)
    try {
      const data = await retryVerbatim(taskId)
      const next: VerbatimNote | undefined = data?.verbatim
      if (!next) throw new Error('后端未返回书面原文')
      setVerbatimOverride(next)
      updateTaskContent(taskId, { verbatim: next }, { force: true })
      if (next.status === 'failed') {
        // 只给中文说明 + 错误码，后端异常原文留在页面的「查看详情」里
        toast.error(verbatimFailureCopy(next.error).message)
      } else {
        toast.success('书面原文已重新生成')
        setViewTab('verbatim')
      }
    } catch (error: any) {
      toast.error(verbatimRetryFailureCopy(error).message)
    } finally {
      setRetryingVerbatim(false)
    }
  }

  const handleAddToKnowledge = async () => {
    const targetId = documentId || currentTask?.id
    if (!targetId || addingToKnowledge) return
    setAddingToKnowledge(true)
    try {
      const record = await exportNoteToVault(targetId)
      const summaryPath = record?.file_path || ''
      const verbatimPath = record?.verbatim_file_path || ''
      toast.success(
        summaryPath
          ? `已加入知识库：${summaryPath}${verbatimPath ? `；原文：${verbatimPath}` : ''}`
          : '已加入知识库',
      )
    } catch (error: any) {
      toast.error(
        error?.msg || error?.message || '加入知识库失败，请先在「设置 → 知识库」配置存放路径'
      )
    } finally {
      setAddingToKnowledge(false)
    }
  }

  if (status === 'idle') {
    return (
      <div className="text-muted-foreground flex h-full w-full flex-col items-center justify-center space-y-3 overflow-y-auto p-4">
        <Idle />
        <div className="text-center">
          <p className="text-foreground text-lg font-bold">输入视频 / 图文 / 播客链接并点击「生成笔记」</p>
          <p className="text-muted-foreground mt-2 text-xs">
            支持哔哩哔哩、YouTube、抖音、快手、小红书、小宇宙播客
          </p>
        </div>
      </div>
    )
  }

  if (status === 'failed' && !isMultiVersion) {
    // 失败：一行中文说明（出了什么事 + 该怎么办）+ 重试按钮 + 可展开日志
    // 失败卡本身较高，容器允许滚动，避免底部按钮被窗口裁掉
    return (
      <div className="text-muted-foreground flex h-full w-full flex-col overflow-y-auto p-3 sm:p-6">
        <div className="m-auto w-full max-w-xl space-y-3">
          <div className="flex justify-center">
            <Error />
          </div>
          {currentTask && <TaskProgress task={currentTask as any} />}
        </div>
      </div>
    )
  }

  const hasContent =
    Boolean(displayContent) && displayContent !== 'loading' && displayContent !== 'empty'
  const tocVisible =
    hasContent && !generating && viewMode === 'preview' && toc.length > 1 && !showTranscribe && showChat !== 'half'
  const hasTranscript = Boolean(currentTask?.transcript?.segments?.length)

  return (
    <div className="flex h-full w-full flex-col overflow-hidden">
      {/* 完成闭环：只在生成页的当前任务上出现，生成中不提前展示 */}
      {!task && currentTask && !generating && <NoteCompletionBar task={currentTask as any} />}
      <MarkdownHeader
        currentTask={currentTask as any}
        isMultiVersion={isMultiVersion}
        currentVerId={currentVerId}
        setCurrentVerId={setCurrentVerId}
        modelName={modelName}
        noteStyleType={noteStyleType}
        noteDepth={noteDepth}
        legacyStyle={legacyStyle}
        mediaType={currentTask?.mediaType}
        platform={currentTask?.platform || currentTask?.audioMeta?.platform}
        duration={currentTask?.audioMeta?.duration}
        status={taskStatus}
        viewMode={viewMode}
        setViewMode={mode => setViewMode(mode as 'map' | 'preview')}
        onCopy={handleCopy}
        onDownload={handleDownload}
        createAt={createTime}
        showTranscribe={showTranscribe}
        setShowTranscribe={setShowTranscribe}
        hasTranscript={hasTranscript}
        showChat={showChat}
        setShowChat={setShowChat}
        showTocButton={tocVisible && !showTocAside}
        onOpenToc={() => setTocDrawerOpen(true)}
        onAddToKnowledge={currentTask ? handleAddToKnowledge : undefined}
        addingToKnowledge={addingToKnowledge}
        verbatimStatus={verbatimStatus}
        viewTab={viewTab}
        onViewTabChange={handleViewTabChange}
        onRetryVerbatim={handleRetryVerbatim}
        retryingVerbatim={retryingVerbatim}
        verbatimGenerating={generating && Boolean(currentTask)}
      />

      {!generating && <VerbatimNotice verbatim={verbatim} />}

      {generating ? (
        // 生成中保留 header：原文 tab 禁用 + spinner，正文区只放细颗粒进度
        <div className="text-muted-foreground flex min-h-0 flex-1 flex-col overflow-y-auto p-3 sm:p-6">
          <div className="m-auto w-full max-w-xl">
            <TaskProgress task={currentTask as any} />
          </div>
        </div>
      ) : viewMode === 'map' ? (
        <div className="bg-background flex w-full flex-1 overflow-hidden">
          <div className="w-full">
            <MarkmapEditor
              value={selectedContent}
              onChange={() => {}}
              height="100%"
              title={currentTask?.audioMeta?.title || '思维导图'}
            />
          </div>
        </div>
      ) : viewTab === 'verbatim' && verbatimOmitted ? (
        // 超过 20 万字符的原文后端只写文件，这里给出文件位置而不是空白页
        <div className="flex min-h-0 flex-1 items-center justify-center overflow-y-auto p-6">
          <div className="max-w-md text-center text-sm">
            <p className="text-foreground font-medium">原文太长，未在页面内联展示</p>
            <p className="text-muted-foreground mt-2 text-xs">
              全文已保存到服务端文件，避免长视频把响应体和本地缓存撑大。
            </p>
            {verbatim?.file && (
              <code className="bg-muted mt-3 block truncate rounded px-2 py-1 font-mono text-[11px]" title={verbatim.file}>
                {verbatim.file}
              </code>
            )}
          </div>
        </div>
      ) : (
        <div ref={layoutRef} className="bg-background flex min-h-0 flex-1 overflow-hidden">
          {hasContent ? (
            <>
              {showChat === 'full' && currentTask ? (
                <div className="h-full w-full">
                  <ChatPanel
                    taskId={currentTask.id}
                    mode="full"
                    onModeChange={setShowChat}
                    providerId={currentTask.formData?.provider_id}
                    modelName={currentTask.formData?.model_name}
                  />
                </div>
              ) : showChat === 'half' && currentTask && !isWide ? (
                <div className="h-full w-full">
                  <ChatPanel
                    taskId={currentTask.id}
                    mode="half"
                    onModeChange={setShowChat}
                    providerId={currentTask.formData?.provider_id}
                    modelName={currentTask.formData?.model_name}
                  />
                </div>
              ) : showTranscribe && !isWide ? (
                <div className="h-full w-full p-2">
                  <TranscriptViewer segments={currentTask?.transcript?.segments} />
                </div>
              ) : (
                <>
                  <div
                    ref={scrollRef}
                    className="min-w-0 flex-1 overflow-y-auto overscroll-contain scroll-smooth"
                  >
                    <article className="mx-auto w-full max-w-[760px] px-4 pt-3 pb-28 sm:px-8 sm:pt-5">
                      <VideoBanner
                        audioMeta={currentTask?.audioMeta}
                        videoUrl={currentTask?.formData?.video_url}
                      />
                      <div ref={proseRef} className="note-prose">
                        <ReactMarkdown
                          remarkPlugins={remarkPlugins}
                          rehypePlugins={rehypePlugins}
                          components={markdownComponents}
                        >
                          {preparedContent}
                        </ReactMarkdown>
                      </div>
                    </article>
                  </div>

                  {tocVisible && showTocAside && (
                    <NoteTocAside items={toc} activeId={activeId} onSelect={handleSelectHeading} />
                  )}

                  {isWide && showTranscribe && (
                    <div className="ml-2 w-2/5 shrink-0">
                      <TranscriptViewer segments={currentTask?.transcript?.segments} />
                    </div>
                  )}

                  {isWide && showChat === 'half' && currentTask && (
                    <div className="ml-2 h-full w-1/2 shrink-0">
                      <ChatPanel
                        taskId={currentTask.id}
                        mode="half"
                        onModeChange={setShowChat}
                        providerId={currentTask.formData?.provider_id}
                        modelName={currentTask.formData?.model_name}
                      />
                    </div>
                  )}
                </>
              )}
            </>
          ) : (
            <div className="flex h-full w-full items-center justify-center">
              <div className="w-[300px] flex-col justify-items-center">
                <div className="bg-primary-light mb-4 flex h-16 w-16 items-center justify-center rounded-full">
                  <ArrowRight className="text-primary h-8 w-8" />
                </div>
                <p className="mb-2 text-neutral-600 dark:text-neutral-300">
                  输入视频 / 图文 / 播客链接并点击"生成笔记"按钮
                </p>
                <p className="text-xs text-neutral-500">
                  支持哔哩哔哩、YouTube、抖音、快手、小红书、小宇宙
                </p>
              </div>
            </div>
          )}
        </div>
      )}

      {tocVisible && (
        <NoteTocDrawer
          open={tocDrawerOpen}
          onOpenChange={setTocDrawerOpen}
          items={toc}
          activeId={activeId}
          onSelect={handleSelectHeading}
        />
      )}

      <NoteLightbox
        items={lightbox?.items || []}
        index={lightbox?.index ?? -1}
        onIndexChange={index => setLightbox(prev => (prev ? { ...prev, index } : prev))}
        onClose={() => setLightbox(null)}
      />
    </div>
  )
})

MarkdownViewer.displayName = 'MarkdownViewer'

export default MarkdownViewer
