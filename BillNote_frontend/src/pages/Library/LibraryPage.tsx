import { FC, useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useWorkspaceStore } from '@/store/workspaceStore'
import { formatDateTime, platformLabel } from '@/lib/workspace'
import { noteDepthLabel, noteStyleTypeLabel } from '@/constant/note'
import type { DocumentSort, WorkspaceDocument } from '@/types/workspace'

/**
 * 书童 · 笔记库。
 *
 * 按 handoff 3.3：标题 + 统计行 → 搜索与筛选 → 卡片网格（按本周 / 更早分组）。
 * 只装完成品：进行中与失败的任务不进这里，统一在生成页与顶部任务状态条。
 * 「上次读到」的卡片左缘保留 24px 朱线段，全列表只有一张。
 */

type FilterKey = 'all' | 'favorite' | 'verbatim'

const SORT_OPTIONS: { value: DocumentSort; label: string }[] = [
  { value: 'created_desc', label: '最新生成' },
  { value: 'created_asc', label: '最早生成' },
  { value: 'duration_desc', label: '时长最长' },
  { value: 'duration_asc', label: '时长最短' },
]

const fmtDuration = (sec?: number | null) => {
  if (!sec || !Number.isFinite(sec) || sec <= 0) return null
  const m = Math.floor(sec / 60)
  const s = Math.floor(sec % 60)
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`
}

const fmtTotalDuration = (seconds: number) => {
  if (seconds <= 0) return null
  const hours = Math.floor(seconds / 3600)
  const minutes = Math.round((seconds % 3600) / 60)
  if (hours > 0) return `${hours} 小时 ${minutes} 分`
  return `${minutes} 分`
}

const charCount = (doc: WorkspaceDocument) => (doc.content ? doc.content.replace(/\s/g, '').length : 0)

const isThisWeek = (iso: string) => {
  const created = new Date(iso).getTime()
  if (!Number.isFinite(created)) return false
  return Date.now() - created < 7 * 24 * 3600 * 1000
}

const LibraryPage: FC = () => {
  const navigate = useNavigate()
  const documents = useWorkspaceStore(state => state.documents)
  const documentsTotal = useWorkspaceStore(state => state.documentsTotal)
  const documentsLoading = useWorkspaceStore(state => state.documentsLoading)
  const documentError = useWorkspaceStore(state => state.documentError)
  const refreshDocuments = useWorkspaceStore(state => state.refreshDocuments)
  const toggleFavorite = useWorkspaceStore(state => state.toggleFavorite)
  const removeDocument = useWorkspaceStore(state => state.removeDocument)

  const [keyword, setKeyword] = useState('')
  const [filter, setFilter] = useState<FilterKey>('all')
  const [sort, setSort] = useState<DocumentSort>('created_desc')

  useEffect(() => {
    refreshDocuments({ page: 1, pageSize: 50 })
  }, [refreshDocuments])

  const visible = useMemo(() => {
    let items = [...documents]
    const kw = keyword.trim().toLowerCase()
    if (kw) {
      items = items.filter(
        d => d.title.toLowerCase().includes(kw) || (d.summary || '').toLowerCase().includes(kw),
      )
    }
    if (filter === 'favorite') items = items.filter(d => d.favorite)
    if (filter === 'verbatim') items = items.filter(d => d.hasVerbatim || d.verbatimContent)
    items.sort((a, b) => {
      if (sort === 'created_asc') return new Date(a.createdAt).getTime() - new Date(b.createdAt).getTime()
      if (sort === 'duration_desc') return (b.duration || 0) - (a.duration || 0)
      if (sort === 'duration_asc') return (a.duration || 0) - (b.duration || 0)
      return new Date(b.createdAt).getTime() - new Date(a.createdAt).getTime()
    })
    return items
  }, [documents, keyword, filter, sort])

  const groups = useMemo(() => {
    const week = visible.filter(d => isThisWeek(d.createdAt))
    const earlier = visible.filter(d => !isThisWeek(d.createdAt))
    return [
      { key: 'week', title: '本周', items: week },
      { key: 'earlier', title: '更早', items: earlier },
    ].filter(group => group.items.length > 0)
  }, [visible])

  const stats = useMemo(() => {
    const totalSeconds = documents.reduce((sum, d) => sum + (d.duration || 0), 0)
    const totalChars = documents.reduce((sum, d) => sum + charCount(d), 0)
    return {
      count: documentsTotal || documents.length,
      duration: fmtTotalDuration(totalSeconds),
      chars: totalChars,
    }
  }, [documents, documentsTotal])

  const firstId = visible[0]?.id

  const renderCard = (doc: WorkspaceDocument) => {
    const duration = fmtDuration(doc.duration)
    const chars = charCount(doc)
    return (
      <div key={doc.id} className="lib-card">
        {doc.id === firstId && <span className="zhu-tick" title="上次读到" />}
        <button
          type="button"
          className="lib-card-main"
          onClick={() => navigate(`/library/${doc.id}`)}
        >
          <div className="thumb">
            <span className="idx">{platformLabel(doc.platform)}</span>
          </div>
          <div className="lib-body">
            <div className="tt">{doc.title}</div>
            <div className="st">
              {duration ? `${duration} → ` : ''}
              {chars.toLocaleString('en-US')} 字
            </div>
            <div className="meta">
              {doc.noteStyleType && <span>{noteStyleTypeLabel(doc.noteStyleType)}</span>}
              {doc.noteDepth && <span>{noteDepthLabel(doc.noteDepth)}</span>}
              <span>{formatDateTime(doc.createdAt)}</span>
            </div>
          </div>
        </button>
        <div className="lib-actions">
          <button
            type="button"
            className="pb-btn pb-btn-quiet pb-btn-sm"
            onClick={() => toggleFavorite(doc.id)}
          >
            {doc.favorite ? '已收藏' : '收藏'}
          </button>
          <button
            type="button"
            className="pb-btn pb-btn-quiet pb-btn-sm"
            onClick={() => {
              if (window.confirm(`确定删除《${doc.title}》吗？`)) removeDocument(doc.id)
            }}
          >
            删除
          </button>
        </div>
      </div>
    )
  }

  return (
    <div className="pb-lib">
      <div className="lib-head">
        <h1 className="pb-title-l">笔记库</h1>
        <p className="pb-meta">
          {stats.count} 篇
          {stats.duration ? ` · 总时长 ${stats.duration}` : ''}
          {stats.chars ? ` · 共 ${stats.chars.toLocaleString('en-US')} 字` : ''}
        </p>
      </div>

      <div className="lib-tools">
        <div className="search">
          <input
            value={keyword}
            onChange={e => setKeyword(e.target.value)}
            placeholder="搜标题、来源、标签…"
            aria-label="搜索笔记"
          />
        </div>
        <div className="pb-seg" role="group" aria-label="筛选">
          {[
            { key: 'all' as const, label: '全部' },
            { key: 'favorite' as const, label: '收藏' },
            { key: 'verbatim' as const, label: '有原文' },
          ].map(item => (
            <button
              key={item.key}
              type="button"
              aria-pressed={filter === item.key}
              onClick={() => setFilter(item.key)}
            >
              {item.label}
            </button>
          ))}
        </div>
        <select
          className="sort"
          value={sort}
          onChange={e => setSort(e.target.value as DocumentSort)}
          aria-label="排序"
        >
          {SORT_OPTIONS.map(item => (
            <option key={item.value} value={item.value}>
              {item.label}
            </option>
          ))}
        </select>
      </div>

      {documentError && <div className="notice info"><span>{documentError}</span></div>}

      {documentsLoading && documents.length === 0 ? (
        <p className="pb-caption" style={{ marginTop: 24 }}>正在加载笔记…</p>
      ) : groups.length === 0 ? (
        <div className="idle-card" style={{ marginTop: 24 }}>
          <p className="pb-read">还没有笔记。0 篇。</p>
          <p className="pb-caption">贴一条链接，整理完成后会出现在这里。</p>
          <div style={{ marginTop: 14 }}>
            <button
              type="button"
              className="pb-btn pb-btn-outline pb-btn-sm"
              onClick={() => navigate('/inbox')}
            >
              去生成
            </button>
          </div>
        </div>
      ) : (
        groups.map(group => (
          <section key={group.key}>
            <div className="section-head">
              <h2>{group.title}</h2>
              <span className="pb-micro">{group.items.length} 篇</span>
            </div>
            <div className="lib-grid">{group.items.map(renderCard)}</div>
          </section>
        ))
      )}
    </div>
  )
}

export default LibraryPage
