import { FC, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import ReactMarkdown from 'react-markdown'
import gfm from 'remark-gfm'
import remarkMath from 'remark-math'
import rehypeKatex from 'rehype-katex'
import rehypeSlug from 'rehype-slug'
import 'katex/dist/katex.min.css'
import toast from 'react-hot-toast'
import { Play } from 'lucide-react'
import { useWorkspaceStore } from '@/store/workspaceStore'
import { useIsDark } from '@/hooks/useTheme'
import { formatDateTime } from '@/lib/workspace'
import { platformLabel } from '@/lib/workspace'
import { noteDepthLabel, noteStyleTypeLabel } from '@/constant/note'
import { safeFileName } from '@/lib/utils'
import { createMarkdownComponents, remarkOriginTimestamp } from '@/components/note/reading/markdown'
import { prepareNoteMarkdown } from '@/components/note/reading/reading'
import VersionHistorySheet from '@/components/note/VersionHistorySheet'
import PushSheet from '@/components/note/PushSheet'
import PosterSheet from '@/components/note/PosterSheet'
import { exportDocx } from '@/services/versions'
import { isDesktop, openExternalUrl } from '@/services/desktop'
import { findOriginTimestamps, linkOriginTimestamps } from '@/lib/originTimestamp'
import { openExternalUrl } from '@/services/desktop'
import MarkmapEditor from '@/components/note/MarkmapComponent'
import ChatPanel from '@/components/note/ChatPanel'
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

/** Word 导出里缺失的截图数 */
const missingShots = (list?: string[]) => (Array.isArray(list) ? list.length : 0)

const download = (filename: string, text: string) => {  const blob = new Blob([text], { type: 'text/markdown;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  a.click()
  URL.revokeObjectURL(url)
}

/** 对照模式的原文段落：把 Content:[mm:ss] 就地换成可点击芯片，纯文本部分原样保留 */
const SrcTimestampText: FC<{ text: string; videoUrl?: string; platform?: string }> = ({
  text,
  videoUrl,
  platform,
}) => {
  const tokens = useMemo(
    () => findOriginTimestamps(text, videoUrl, platform),
    [text, videoUrl, platform],
  )
  if (tokens.length === 0) return <>{text}</>
  const nodes: React.ReactNode[] = []
  let cursor = 0
  tokens.forEach((token, index) => {
    if (token.start > cursor) nodes.push(text.slice(cursor, token.start))
    if (token.url) {
      const url = token.url
      nodes.push(
        <a
          key={`${token.start}-${index}`}
          href={url}
          target="_blank"
          rel="noopener noreferrer"
          className="note-time-chip"
          title="跳转到原片对应时间"
          onClick={e => {
            e.preventDefault()
            openExternalUrl(url).catch(() => window.open(url, '_blank', 'noopener,noreferrer'))
          }}
        >
          <Play className="h-3 w-3" />
          原片 {token.label}
        </a>,
      )
    } else {
      nodes.push(<span key={`${token.start}-${index}`}>{token.raw}</span>)
    }
    cursor = token.end
  })
  if (cursor < text.length) nodes.push(text.slice(cursor))
  return <>{nodes}</>
}

/** 原文按空行拆段：对照模式右侧逐段可点 */
const splitParagraphs = (markdown: string) =>
  markdown
    .split(/\n{2,}/)
    .map(block => block.trim())
    .filter(Boolean)

/** 字符二元组集合：中文没有空格分词，用相邻两字做特征比按词更稳 */
const bigrams = (text: string): Set<string> => {
  const clean = text.replace(/\s+/g, '')
  const set = new Set<string>()
  for (let i = 0; i < clean.length - 1; i += 1) set.add(clean.slice(i, i + 2))
  return set
}

/** Dice 系数：两个二元组集合的重合度，0–1 */
const dice = (a: Set<string>, b: Set<string>): number => {
  if (a.size === 0 || b.size === 0) return 0
  let hit = 0
  for (const gram of a) if (b.has(gram)) hit += 1
  return (2 * hit) / (a.size + b.size)
}

/** 低于这个重合度就不算「真的对上」，交给两侧已知锚点插值 */
const ANCHOR_THRESHOLD = 0.18

/**
 * 原文段 → 笔记块的锚点映射（逐句对齐的核心）。
 *
 * 不用「每段各取最高分」：原文里一句短开场白（「大家好，今天聊 Transformer」）
 * 会因为和结尾块共享一个词就拿到不低的分数，把后面所有段落的顺序全部带歪。
 * 这里改用全局单调对齐（动态规划）：在「顺序不能回退」的前提下让总分最高，
 * 于是开场白只会落在开头，不会跳到结尾。
 *
 *   1) 逐段算原文与每个笔记块的二元组重合度；
 *   2) 动态规划求单调对齐，取总分最高的那组配对；
 *   3) 分数达标的配对成为锚点，其余段落在前后两个已知锚点之间线性插值 ——
 *      已知句子精确对位，未知句子也落在它该在的区间里。
 * 返回的数组长度与原文段数一致，值是笔记块下标（-1 表示笔记栏没有内容）。
 */
const buildAnchors = (srcTexts: string[], noteTexts: string[]): number[] => {
  const n = srcTexts.length
  const m = noteTexts.length
  if (n === 0) return []
  if (m === 0) return srcTexts.map(() => -1)

  const srcGrams = srcTexts.map(bigrams)
  const noteGrams = noteTexts.map(bigrams)
  const score = srcTexts.map((_, i) => noteTexts.map((__, j) => dice(srcGrams[i], noteGrams[j])))

  // dp[i][j]：前 i 段原文与前 j 个笔记块的最大累计分；bt 记录回溯方向
  const dp: number[][] = Array.from({ length: n + 1 }, () => new Array<number>(m + 1).fill(0))
  const bt: number[][] = Array.from({ length: n + 1 }, () => new Array<number>(m + 1).fill(0))
  for (let i = 1; i <= n; i += 1) {
    for (let j = 1; j <= m; j += 1) {
      const diag = dp[i - 1][j - 1] + score[i - 1][j - 1]
      const up = dp[i - 1][j]
      const left = dp[i][j - 1]
      if (diag >= up && diag >= left) {
        dp[i][j] = diag
        bt[i][j] = 0
      }
      else if (up >= left) {
        dp[i][j] = up
        bt[i][j] = 1
      }
      else {
        dp[i][j] = left
        bt[i][j] = 2
      }
    }
  }

  // 回溯取出配对
  const pairs = new Map<number, number>()
  let i = n
  let j = m
  while (i > 0 && j > 0) {
    const move = bt[i][j]
    if (move === 0) {
      if (score[i - 1][j - 1] >= ANCHOR_THRESHOLD) pairs.set(i - 1, j - 1)
      i -= 1
      j -= 1
    }
    else if (move === 1) {
      i -= 1
    }
    else {
      j -= 1
    }
  }

  // 已知锚点；没配上的段落留空
  const anchors: (number | null)[] = srcTexts.map((_, idx) => pairs.get(idx) ?? null)

  // 两端补哨兵后线性插值
  const points: Array<[number, number]> = []
  if (anchors[0] === null) points.push([0, 0])
  anchors.forEach((idx, idx2) => {
    if (idx !== null) points.push([idx2, idx])
  })
  if (anchors[n - 1] === null) points.push([n - 1, m - 1])

  return anchors.map((idx, k) => {
    if (idx !== null) return idx
    let left = points[0]
    let right = points[points.length - 1]
    for (let p = 0; p < points.length - 1; p += 1) {
      if (points[p][0] <= k && k <= points[p + 1][0]) {
        left = points[p]
        right = points[p + 1]
        break
      }
    }
    if (right[0] === left[0]) return left[1]
    const t = (k - left[0]) / (right[0] - left[0])
    return Math.round(left[1] + (right[1] - left[1]) * t)
  })
}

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
  const [versionsOpen, setVersionsOpen] = useState(false)
  const [pushOpen, setPushOpen] = useState(false)
  const [posterOpen, setPosterOpen] = useState(false)
  const [activePara, setActivePara] = useState(0)

  const scrollRef = useRef<HTMLDivElement>(null)
  const noteColRef = useRef<HTMLDivElement>(null)
  const srcColRef = useRef<HTMLDivElement>(null)
  // 笔记栏顶层块：渲染后从 DOM 收集，供锚点映射与定位使用
  const noteBlocksRef = useRef<HTMLElement[]>([])
  // 原文段 → 笔记块下标
  const anchorsRef = useRef<number[]>([])
  // 正在由点击触发的滚动期间不响应反向联动，避免两边互相拉扯
  const lockRef = useRef<'note' | 'src' | null>(null)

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
  // srcMarkdown 保留原始书面稿，供复制 / 导出与对照锚点使用；
  // srcRenderMarkdown 只在渲染期注入跳转链接，不污染导出文本。
  const srcMarkdown = useMemo(
    () => (doc?.verbatimContent ? prepareNoteMarkdown(doc.verbatimContent) : ''),
    [doc?.verbatimContent],
  )
  const srcRenderMarkdown = useMemo(
    () => linkOriginTimestamps(srcMarkdown, doc?.videoUrl, doc?.platform),
    [srcMarkdown, doc?.videoUrl, doc?.platform],
  )
  const srcParagraphs = useMemo(() => splitParagraphs(srcMarkdown), [srcMarkdown])
  const srcAvailable = srcParagraphs.length > 0

  /** 收集笔记栏顶层块并重算锚点：笔记渲染完、原文变化时都要重算 */
  const refreshAnchors = useCallback(() => {
    const root = noteColRef.current?.querySelector('.rd-article')
    if (!root) {
      noteBlocksRef.current = []
      anchorsRef.current = []
      return
    }
    const blocks = Array.from(root.children).filter(
      (el): el is HTMLElement => el instanceof HTMLElement && (el.textContent || '').trim() !== '',
    )
    noteBlocksRef.current = blocks
    anchorsRef.current = buildAnchors(
      srcParagraphs,
      blocks.map(el => (el.textContent || '').trim()),
    )
    // 清掉旧高亮，避免切换文档后残留
    blocks.forEach(el => el.removeAttribute('data-active'))
  }, [srcParagraphs])

  /**
   * 给笔记栏锚点块打高亮：两侧始终只有一处。
   * 直接改 DOM 而不只靠 effect —— 点第一段时 activePara 本来就是 0，
   * 状态没变化就不会重渲染，只靠 effect 那一侧永远标不上。
   */
  const applyNoteHighlight = useCallback((srcIndex: number) => {
    const blocks = noteBlocksRef.current
    blocks.forEach(el => el.removeAttribute('data-active'))
    const target = anchorsRef.current[srcIndex]
    if (target !== undefined && target >= 0 && blocks[target]) {
      blocks[target].setAttribute('data-active', 'true')
    }
  }, [])

  // activePara 被别处改动时（切模式等）也同步一次
  useEffect(() => {
    applyNoteHighlight(activePara)
  }, [activePara, mode, applyNoteHighlight])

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

  // 对照模式下笔记栏渲染完才能收集块并算锚点
  useEffect(() => {
    if (mode !== 'compare') return
    const timer = window.setTimeout(refreshAnchors, 0)
    return () => window.clearTimeout(timer)
  }, [mode, noteMarkdown, srcParagraphs, refreshAnchors])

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

  /** FR-28：导出 Word（后端生成 .docx，桌面端用系统默认程序打开，Web 端复制路径） */
  const handleExportWord = async () => {
    if (!doc) return
    try {
      const result = await exportDocx(doc.id)
      if (missingShots(result.missing_screenshots)) {
        toast('部分截图缺失，已用文字占位', { icon: '⚠️' })
      }
      if (isDesktop) {
        await openExternalUrl(result.file_path.replace(/\\/g, '/'))
        toast.success('Word 已导出并打开')
      } else {
        await navigator.clipboard.writeText(result.file_path)
        toast.success(`Word 已导出，路径已复制：${result.file_path}`)
      }
    } catch (err: any) {
      toast.error(err?.msg || 'Word 导出失败')
    }
  }

  /** 版本回滚成功后重新拉取正文 */
  const handleRestored = () => {
    getDocumentById(id)
      .then(result => {
        if (result) setDoc(result)
      })
      .catch(() => {})
  }

  const handleDelete = () => {
    if (!doc) return
    if (!window.confirm(`确定删除《${doc.title}》吗？`)) return
    removeDocument(doc.id)
    navigate('/library')
  }

  /**
   * 把某一栏滚到指定元素，让它顶部对齐栏顶（留 16px 余量避免贴边）。
   * 用 getBoundingClientRect 算相对位移：offsetTop 的基准是 offsetParent，
   * 栏本身没有定位时基准会跑到更外层，算出来的位置是错的。
   */
  const scrollIntoColumn = (col: HTMLElement, el: HTMLElement, lock: 'note' | 'src') => {
    const delta = el.getBoundingClientRect().top - col.getBoundingClientRect().top
    const top = col.scrollTop + delta - 16
    lockRef.current = lock
    col.scrollTo({ top: Math.max(0, top), behavior: 'smooth' })
    window.setTimeout(() => { lockRef.current = null }, 600)
  }

  /** 把笔记栏滚到指定块 */
  const scrollNoteToBlock = (blockIndex: number) => {
    const col = noteColRef.current
    const block = noteBlocksRef.current[blockIndex]
    if (!col || !block) return
    scrollIntoColumn(col, block, 'note')
  }

  /** 对照模式：点右侧原文段，左侧滚到锚点对应的笔记块 */
  const jumpToParagraph = (index: number) => {
    setActivePara(index)
    applyNoteHighlight(index)
    const target = anchorsRef.current[index]
    if (target === undefined || target < 0) return
    scrollNoteToBlock(target)
  }

  /** 反向联动：点左侧笔记块，右侧滚到锚点最接近的原文段 */
  const jumpToNoteBlock = (blockIndex: number) => {
    const anchors = anchorsRef.current
    if (anchors.length === 0) return
    let best = 0
    let bestGap = Number.POSITIVE_INFINITY
    anchors.forEach((anchor, i) => {
      const gap = Math.abs(anchor - blockIndex)
      if (gap < bestGap) {
        bestGap = gap
        best = i
      }
    })
    setActivePara(best)
    applyNoteHighlight(best)
    const col = srcColRef.current
    const seg = col?.querySelector<HTMLElement>(`[data-seg="${best}"]`)
    if (!col || !seg) return
    scrollIntoColumn(col, seg, 'src')
  }

  /** 点笔记栏任意位置：找到被点的是第几个顶层块 */
  const handleNoteClick = (event: React.MouseEvent<HTMLDivElement>) => {
    const root = noteColRef.current?.querySelector('.rd-article')
    if (!root) return
    let node = event.target as HTMLElement | null
    while (node && node.parentElement !== root) node = node.parentElement
    if (!node) return
    const index = noteBlocksRef.current.indexOf(node)
    if (index >= 0) jumpToNoteBlock(index)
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
              {(doc.collections || []).map(c => (
                <button
                  key={c.id}
                  type="button"
                  className="coll-chip"
                  title="跳到笔记库并按此合集筛选"
                  onClick={() => navigate(`/library?collection=${c.id}`)}
                >
                  {c.name}
                </button>
              ))}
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
            className="pb-btn pb-btn-outline pb-btn-sm"
            onClick={handleExportWord}
          >
            Word
          </button>
          <button
            type="button"
            className="pb-btn pb-btn-outline pb-btn-sm"
            onClick={() => setPushOpen(true)}
          >
            推送
          </button>
          <button
            type="button"
            className="pb-btn pb-btn-outline pb-btn-sm"
            onClick={() => setPosterOpen(true)}
          >
            海报
          </button>
          <button
            type="button"
            className="pb-btn pb-btn-quiet pb-btn-sm"
            onClick={() => setVersionsOpen(true)}
          >
            历史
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
                {srcRenderMarkdown}
              </ReactMarkdown>
            </article>
          </div>
        </div>
      )}

      {/* 对照（笔记 ↔ 原文）：左 600 / 1px 书脊 / 右 400，两侧按锚点逐句对齐 */}
      {mode === 'compare' && (
        <div className="rd-compare">
          <div className="col" ref={noteColRef} onClick={handleNoteClick}>
            <div className="col-head">笔记 · 书童整理</div>
            <article className="rd-article" data-note-col="true">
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
          <div className="col" ref={srcColRef}>
            <div className="col-head">
              原文 · 书面稿 · 已去口水、补标点、分段 · {srcParagraphs.length} 段
            </div>
            {srcParagraphs.map((para, index) => (
              <div
                key={index}
                className="seg"
                data-seg={index}
                data-active={index === activePara}
                onClick={() => jumpToParagraph(index)}
              >
                <p className="pb-prose" style={{ margin: 0 }}>
                  <SrcTimestampText
                    text={para}
                    videoUrl={doc?.videoUrl}
                    platform={doc?.platform}
                  />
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

      {/* 版本历史（FR-29）：对照 + 回滚 */}
      {versionsOpen && (
        <VersionHistorySheet
          documentId={doc.id}
          currentContent={doc.content || ''}
          onClose={() => setVersionsOpen(false)}
          onRestored={handleRestored}
        />
      )}

      {/* 推送到外部（FR-30） */}
      {pushOpen && (
        <PushSheet
          documentId={doc.id}
          documentTitle={doc.title}
          onClose={() => setPushOpen(false)}
        />
      )}

      {/* 长图海报（FR-28） */}
      {posterOpen && (
        <PosterSheet
          title={doc.title}
          content={doc.content || ''}
          platform={doc.platform}
          videoUrl={doc.videoUrl}
          onClose={() => setPosterOpen(false)}
        />
      )}
    </div>
  )
}

export default ReadingPage
