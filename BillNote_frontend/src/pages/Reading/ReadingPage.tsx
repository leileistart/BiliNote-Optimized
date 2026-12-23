import { FC, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import ReactMarkdown from 'react-markdown'
import gfm from 'remark-gfm'
import remarkMath from 'remark-math'
import rehypeKatex from 'rehype-katex'
import rehypeSlug from 'rehype-slug'
import 'katex/dist/katex.min.css'
import toast from 'react-hot-toast'
import { useWorkspaceStore } from '@/store/workspaceStore'
import { useIsDark } from '@/hooks/useTheme'
import { formatDateTime } from '@/lib/workspace'
import { platformLabel } from '@/lib/workspace'
import { noteDepthLabel, noteStyleTypeLabel } from '@/constant/note'
import { safeFileName } from '@/lib/utils'
import { createMarkdownComponents, remarkOriginTimestamp } from '@/pages/HomePage/components/note-reading/markdown'
import { prepareNoteMarkdown } from '@/pages/HomePage/components/note-reading/reading'
import MarkmapEditor from '@/pages/HomePage/components/MarkmapComponent'
import ChatPanel from '@/pages/HomePage/components/ChatPanel'
import type { WorkspaceDocument } from '@/types/workspace'

/**
 * 书童 · 阅读页（二级页面，不占导航位）。
 *
 * 按 handoff 3.2：标题区（面包屑 / 标题 / 元信息 / 模式切换 / 动作）→ 正文。
 * 模式为 笔记 / 原文 / 对照 三态，导图整栏切换；转写与问答收在二级入口。
 * 正文栏左缘一条 1px 朱线表示阅读进度；失败时整页切换为失败态，不出现朱线。
 */

type ReadMode = 'note' | 'src' | 'compare' | 'mindmap'

const BASE_URL = (String(import.meta.env.VITE_API_BASE_URL || '').replace('/api', '') || '').replace(
  /\/$/,
  '',
)

const remarkPlugins = [gfm, remarkMath, remarkOriginTimestamp]
const rehypePlugins = [rehypeKatex, rehypeSlug]

const fmtDuration = (sec?: number | null) => {
  if (!sec || !Number.isFinite(sec) || sec <= 0) return null
  const m = Math.floor(sec / 60)
  const s = Math.floor(sec % 60)
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`
}

const download = (filename: string, text: string) => {
  const blob = new Blob([text], { type: 'text/markdown;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  a.click()
  URL.revokeObjectURL(url)
}

/** 原文按空行拆段：对照模式右侧逐段可点 */
const splitParagraphs = (markdown: string) =>
  markdown
    .split(/\n{2,}/)
    .map(block => block.trim())
    .filter(Boolean)

const ReadingPage: FC = () => {
  const { id = '' } = useParams()
  const navigate = useNavigate()
  const isDark = useIsDark()
  const getDocumentById = useWorkspaceStore(state => state.getDocumentById)
  const toggleFavorite = useWorkspaceStore(state => state.toggleFavorite)
  const removeDocument = useWorkspaceStore(state => state.removeDocument)

  const [doc, setDoc] = useState<WorkspaceDocument | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [mode, setMode] = useState<ReadMode>('note')
  const [pct, setPct] = useState(0)
  const [firstPaint, setFirstPaint] = useState(true)
  const [transcriptOpen, setTranscriptOpen] = useState(false)
  const [chatOpen, setChatOpen] = useState(false)
  const [activePara, setActivePara] = useState(0)

  const scrollRef = useRef<HTMLDivElement>(null)
  const noteColRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setError(null)
    getDocumentById(id)
      .then(result => {
        if (cancelled) return
        if (!result) setError('没有找到这篇笔记，可能已被删除或尚未同步到本地。')
        else setDoc(result)
      })
      .catch(err => {
        if (!cancelled) setError(err?.message || '笔记加载失败')
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [id, getDocumentById])

  const noteMarkdown = useMemo(() => {
    const prepared = prepareNoteMarkdown(doc?.content || '')
    // 笔记正文首行 H1 与页面标题重复：标题只在标题区出现一次
    return prepared.replace(/^#\s+(.+)\r?\n+/, (match, heading) =>
      String(heading).trim() === (doc?.title || '').trim() ? '' : match,
    )
  }, [doc?.content, doc?.title])
  const srcMarkdown = useMemo(
    () => (doc?.verbatimContent ? prepareNoteMarkdown(doc.verbatimContent) : ''),
    [doc?.verbatimContent],
  )
  const srcParagraphs = useMemo(() => splitParagraphs(srcMarkdown), [srcMarkdown])
  const srcAvailable = srcParagraphs.length > 0

  const markdownComponents = useMemo(
    () => createMarkdownComponents({ baseUrl: BASE_URL, dark: isDark, onOpenImage: () => {} }),
    [isDark],
  )

  const onScroll = useCallback(() => {
    const el = scrollRef.current
    if (!el) return
    const total = el.scrollHeight - el.clientHeight
    setPct(total > 0 ? Math.min(100, Math.round((el.scrollTop / total) * 100)) : 0)
  }, [])

  // 首次进入：朱线从 0 长到当前进度，只走一次
  useEffect(() => {
    if (!doc) return
    const timer = window.setTimeout(() => setFirstPaint(false), 700)
    return () => window.clearTimeout(timer)
  }, [doc])

  const charCount = useMemo(
    () => (doc?.content ? doc.content.replace(/\s/g, '').length : 0),
    [doc?.content],
  )

  const handleCopy = async () => {
    const text = mode === 'src' ? srcMarkdown : noteMarkdown
    if (!text) return
    try {
      await navigator.clipboard.writeText(text)
      toast.success(mode === 'src' ? '原文已复制' : '笔记已复制')
    } catch {
      toast.error('复制失败，请手动选择文本复制')
    }
  }

  const handleExport = (which: 'note' | 'src') => {
    if (!doc) return
    const title = safeFileName(doc.title || '笔记')
    if (which === 'note') download(`${title}-笔记.md`, noteMarkdown)
    else if (srcMarkdown) download(`${title}-原文.md`, srcMarkdown)
    else toast.error('这篇还没有原文')
  }

  const handleFavorite = () => {
    if (!doc) return
    toggleFavorite(doc.id)
    setDoc({ ...doc, favorite: !doc.favorite })
  }

  const handleDelete = () => {
    if (!doc) return
    if (!window.confirm(`确定删除《${doc.title}》吗？`)) return
    removeDocument(doc.id)
    navigate('/library')
  }

  /** 对照模式：点右侧原文段落，左侧按比例滚到对应位置 */
  const jumpToParagraph = (index: number) => {
    setActivePara(index)
    const col = noteColRef.current
    if (!col || srcParagraphs.length === 0) return
    const ratio = index / Math.max(1, srcParagraphs.length - 1)
    col.scrollTo({ top: (col.scrollHeight - col.clientHeight) * ratio, behavior: 'smooth' })
  }

  if (loading) {
    return (
      <div className="pb-read">
        <p className="pb-caption">正在加载笔记…</p>
      </div>
    )
  }

  // 失败态：整页切换，无朱线；先说还剩什么，再说缺什么，最后给一个动作
  if (error || !doc) {
    return (
      <div className="pb-read">
        <div className="fail-card" style={{ marginTop: 46 }}>
          <h2>这次没整理成。</h2>
          <p className="pb-caption" style={{ marginTop: 8 }}>
            {error || '没有找到这篇笔记。'}
          </p>
          <div className="fail-actions">
            <button
              type="button"
              className="pb-btn pb-btn-outline"
              onClick={() => navigate('/library')}
            >
              返回笔记库
            </button>
            <button
              type="button"
              className="pb-btn pb-btn-quiet"
              onClick={() => window.location.reload()}
            >
              重试
            </button>
          </div>
        </div>
      </div>
    )
  }

  const duration = fmtDuration(doc.duration)

  return (
    <div className="pb-read">
      <div className="rd-head">
        <div className="rd-top">
          <div>
            <button
              type="button"
              className="pb-btn pb-btn-quiet pb-btn-sm"
              onClick={() => navigate('/library')}
            >
              ← 笔记库
            </button>
            <h1 className="pb-title-l" style={{ marginTop: 6 }}>
              {doc.title}
            </h1>
            <div className="rd-meta">
              <span>{platformLabel(doc.platform)}</span>
              {duration && <span className="pb-num">{duration}</span>}
              <span className="pb-num">{charCount.toLocaleString('en-US')} 字</span>
              <span>原文 {srcParagraphs.length} 段</span>
              {doc.noteStyleType && <span>{noteStyleTypeLabel(doc.noteStyleType)}</span>}
              {doc.noteDepth && <span>{noteDepthLabel(doc.noteDepth)}</span>}
              <span>生成于 {formatDateTime(doc.createdAt)}</span>
            </div>
          </div>
        </div>

        <div className="rd-actions">
          <div className="pb-seg" role="group" aria-label="阅读模式">
            <button
              type="button"
              aria-pressed={mode === 'note'}
              onClick={() => setMode('note')}
            >
              笔记
            </button>
            <button
              type="button"
              aria-pressed={mode === 'src'}
              disabled={!srcAvailable}
              title={srcAvailable ? undefined : '原文未整理完成'}
              onClick={() => setMode('src')}
            >
              原文
            </button>
            <button
              type="button"
              aria-pressed={mode === 'compare'}
              disabled={!srcAvailable}
              title={srcAvailable ? undefined : '原文未整理完成，对照不可用'}
              onClick={() => setMode('compare')}
            >
              对照
            </button>
            <button
              type="button"
              aria-pressed={mode === 'mindmap'}
              onClick={() => setMode('mindmap')}
            >
              导图
            </button>
          </div>

          <button type="button" className="pb-btn pb-btn-outline pb-btn-sm" onClick={handleCopy}>
            复制
          </button>
          <button
            type="button"
            className="pb-btn pb-btn-outline pb-btn-sm"
            onClick={() => handleExport(mode === 'src' ? 'src' : 'note')}
          >
            导出
          </button>
          <button
            type="button"
            className="pb-btn pb-btn-quiet pb-btn-sm"
            onClick={() => setChatOpen(true)}
          >
            问答
          </button>
          <button
            type="button"
            className="pb-btn pb-btn-quiet pb-btn-sm"
            onClick={handleFavorite}
          >
            {doc.favorite ? '已收藏' : '收藏'}
          </button>
          <button type="button" className="pb-btn pb-btn-quiet pb-btn-sm" onClick={handleDelete}>
            删除
          </button>
        </div>
      </div>

      {/* 笔记（默认） */}
      {mode === 'note' && (
        <div className="rd-col">
          <span className="zhu-track" />
          <span
            className={`zhu${firstPaint ? ' zhu-first' : ''}`}
            style={{ height: `${pct}%` }}
          />
          <div className="rd-scroll" ref={scrollRef} onScroll={onScroll}>
            <article className="rd-article">
              <ReactMarkdown
                remarkPlugins={remarkPlugins}
                rehypePlugins={rehypePlugins}
                components={markdownComponents as any}
              >
                {noteMarkdown}
              </ReactMarkdown>
            </article>
          </div>
        </div>
      )}

      {/* 原文（单栏） */}
      {mode === 'src' && (
        <div className="rd-col">
          <div className="rd-scroll">
            <div className="rd-src-head">
              原文 · 书面稿 · 已去口水、补标点、分段 · {srcParagraphs.length} 段
            </div>
            <article className="rd-article">
              <ReactMarkdown
                remarkPlugins={remarkPlugins}
                rehypePlugins={rehypePlugins}
                components={markdownComponents as any}
              >
                {srcMarkdown}
              </ReactMarkdown>
            </article>
          </div>
        </div>
      )}

      {/* 对照（笔记 ↔ 原文）：左 600 / 1px 书脊 / 右 400 */}
      {mode === 'compare' && (
        <div className="rd-compare">
          <div className="col" ref={noteColRef}>
            <div className="col-head">笔记 · 书童整理</div>
            <article className="rd-article">
              <ReactMarkdown
                remarkPlugins={remarkPlugins}
                rehypePlugins={rehypePlugins}
                components={markdownComponents as any}
              >
                {noteMarkdown}
              </ReactMarkdown>
            </article>
          </div>
          <div className="spine" />
          <div className="col">
            <div className="col-head">
              原文 · 书面稿 · 已去口水、补标点、分段 · {srcParagraphs.length} 段
            </div>
            {srcParagraphs.map((para, index) => (
              <div
                key={index}
                className="seg"
                data-active={index === activePara}
                onClick={() => jumpToParagraph(index)}
              >
                <p className="pb-read" style={{ margin: 0 }}>
                  {para}
                </p>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* 导图：整栏切换 */}
      {mode === 'mindmap' && (
        <div className="rd-mindmap">
          <MarkmapEditor
            value={noteMarkdown}
            onChange={() => {}}
            height="70vh"
            title={safeFileName(doc.title || '笔记')}
          />
        </div>
      )}

      <div className="rd-foot">
        <span className="pb-caption">转写是原始素材：口语、重复与断句都保留，整理成原文时才会去掉。</span>
        <button
          type="button"
          className="pb-btn pb-btn-quiet pb-btn-sm"
          onClick={() => setTranscriptOpen(true)}
        >
          查看转写 · {doc.segments?.length || 0} 段
        </button>
      </div>

      {/* 转写：二级入口，默认不露脸 */}
      {transcriptOpen && (
        <div className="sheet">
          <div className="scrim" onClick={() => setTranscriptOpen(false)} />
          <div className="panel">
            <div className="panel-head">
              <div>
                <h2 className="pb-title-m">查看转写 · {doc.segments?.length || 0} 段</h2>
                <p className="pb-caption">机器记录，未校对 · 只在怀疑整理出错时进入。</p>
              </div>
              <button
                type="button"
                className="pb-btn pb-btn-quiet pb-btn-sm"
                onClick={() => setTranscriptOpen(false)}
              >
                关闭
              </button>
            </div>
            {(doc.segments || []).map((seg, index) => (
              <div key={index} className="tr-row">
                <span className="t pb-num">{fmtDuration(seg.start) || '00:00'}</span>
                <span className="x">{seg.text}</span>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* 问答：基于这一篇的笔记 */}
      {chatOpen && (
        <div className="sheet">
          <div className="scrim" onClick={() => setChatOpen(false)} />
          <div className="panel">
            <div className="panel-head">
              <div>
                <h2 className="pb-title-m">问答</h2>
                <p className="pb-caption">基于这一篇的笔记 · 回答会标出引用来源。</p>
              </div>
              <button
                type="button"
                className="pb-btn pb-btn-quiet pb-btn-sm"
                onClick={() => setChatOpen(false)}
              >
                关闭
              </button>
            </div>
            <ChatPanel
              taskId={doc.taskId || doc.id}
              mode="half"
              onModeChange={() => {}}
              providerId={doc.providerId}
              modelName={doc.modelName}
            />
          </div>
        </div>
      )}
    </div>
  )
}

export default ReadingPage
