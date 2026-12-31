import { FC, useEffect, useMemo, useState } from 'react'
import toast from 'react-hot-toast'
import {
  createCollection,
  deleteCollection,
  listCollections,
  setDocumentCollections,
  updateCollection,
  type LibraryCollection,
} from '@/services/collection'
import { useNavigate } from 'react-router-dom'
import { useWorkspaceStore } from '@/store/workspaceStore'
import { formatDateTime } from '@/lib/workspace'
import { videoPlatforms } from '@/constant/note'
import type { DocumentSort, WorkspaceDocument } from '@/types/workspace'
import NoteCover, { cardStatText } from '@/components/NoteCover'

/**
 * 书童 · 笔记库（按 1.0.6 已确认界面稿）。
 *
 * 只装完成品：进行中与失败任务在生成页「贴边状态条」，不进这里。
 * 工具行：搜索 + 全部/星标/有原文（带数量）+ 平台▾ + 排序▾；
 * 分组：仅时间排序时按「近 7 天 / 更早」分组（最早生成时翻转顺序），按时长排序平铺。
 */

type FilterKey = 'all' | 'star' | 'verbatim'

const SORT_OPTIONS: { value: DocumentSort; label: string }[] = [
  { value: 'created_desc', label: '最新生成' },
  { value: 'created_asc', label: '最早生成' },
  { value: 'duration_desc', label: '时长最长' },
  { value: 'duration_asc', label: '时长最短' },
]

const fmtTotalDuration = (seconds: number) => {
  if (seconds <= 0) return null
  const totalMinutes = Math.round(seconds / 60)
  const hours = Math.floor(totalMinutes / 60)
  const minutes = totalMinutes % 60
  if (hours > 0) return minutes > 0 ? `${hours} 小时 ${minutes} 分` : `${hours} 小时`
  return `${totalMinutes} 分`
}

const charCount = (doc: WorkspaceDocument) =>
  doc.charCount ?? (doc.content ? doc.content.replace(/\s/g, '').length : 0)

const isWithin7Days = (iso: string) => {
  const created = new Date(iso).getTime()
  if (!Number.isFinite(created)) return false
  return Date.now() - created < 7 * 24 * 3600 * 1000
}

const hasVerbatimNote = (doc: WorkspaceDocument) =>
  Boolean(doc.hasVerbatim || doc.verbatimContent)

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
  const [platform, setPlatform] = useState('all')
  const [sort, setSort] = useState<DocumentSort>('created_desc')
  // FR-25：合集筛选与管理（不加侧栏，收在工具行下拉与弹窗里，D-12）
  const [collections, setCollections] = useState<LibraryCollection[]>([])
  const [collFilter, setCollFilter] = useState<string>('all')
  const [assignDoc, setAssignDoc] = useState<WorkspaceDocument | null>(null)
  const [assignIds, setAssignIds] = useState<number[]>([])
  const [assignNewName, setAssignNewName] = useState('')
  const [manageOpen, setManageOpen] = useState(false)
  const [manageRename, setManageRename] = useState<{ id: number; name: string } | null>(null)

  useEffect(() => {
    refreshDocuments({ page: 1, pageSize: 100 })
  }, [refreshDocuments])

  const loadCollections = async () => {
    try {
      setCollections(await listCollections())
    } catch {
      /* 合集加载失败不阻塞笔记列表 */
    }
  }

  useEffect(() => {
    loadCollections()
  }, [])

  // 先按搜索与平台收窄，再算三态数量：切换「全部 / 星标 / 有原文」时数字不会跳来跳去
  const baseList = useMemo(() => {
    const kw = keyword.trim().toLowerCase()
    return documents.filter(doc => {
      if (kw) {
        const haystack = `${doc.title} ${doc.summary || ''} ${doc.tags.join(' ')} ${(doc.collections || []).map(c => c.name).join(' ')}`.toLowerCase()
        if (!haystack.includes(kw)) return false
      }
      if (platform !== 'all' && doc.platform !== platform) return false
      return true
    })
  }, [documents, keyword, platform])

  // 合集筛选：all=全部；none=未归类；数字=指定合集
  const collVisible = useMemo(() => {
    if (collFilter === 'all') return baseList
    if (collFilter === 'none') return baseList.filter(d => (d.collections || []).length === 0)
    const id = Number(collFilter)
    return baseList.filter(d => (d.collections || []).some(c => c.id === id))
  }, [baseList, collFilter])

  const counts = useMemo(
    () => ({
      all: baseList.length,
      star: baseList.filter(d => d.favorite).length,
      verbatim: baseList.filter(hasVerbatimNote).length,
    }),
    [baseList],
  )

  const visible = useMemo(() => {
    const items = collVisible.filter(doc => {
      if (filter === 'star') return doc.favorite
      if (filter === 'verbatim') return hasVerbatimNote(doc)
      return true
    })
    const time = (d: WorkspaceDocument) => {
      const t = new Date(d.createdAt).getTime()
      return Number.isNaN(t) ? 0 : t
    }
    return [...items].sort((a, b) => {
      if (sort === 'created_asc') return time(a) - time(b)
      if (sort === 'duration_desc') return (b.duration || 0) - (a.duration || 0)
      if (sort === 'duration_asc') return (a.duration || 0) - (b.duration || 0)
      return time(b) - time(a)
    })
  }, [collVisible, filter, sort])

  const isTimeSort = sort === 'created_desc' || sort === 'created_asc'

  const groups = useMemo(() => {
    const week = visible.filter(d => isWithin7Days(d.createdAt))
    const earlier = visible.filter(d => !isWithin7Days(d.createdAt))
    const list = [
      { key: 'week', title: '近 7 天', items: week },
      { key: 'earlier', title: '更早', items: earlier },
    ]
    const ordered = sort === 'created_asc' ? [...list].reverse() : list
    return ordered.filter(group => group.items.length > 0)
  }, [visible, sort])

  const stats = useMemo(() => {
    const totalSeconds = documents.reduce((sum, d) => sum + (d.duration || 0), 0)
    const totalChars = documents.reduce((sum, d) => sum + charCount(d), 0)
    return {
      count: documentsTotal || documents.length,
      duration: fmtTotalDuration(totalSeconds),
      chars: totalChars,
    }
  }, [documents, documentsTotal])

  const isFiltering = Boolean(keyword.trim()) || filter !== 'all' || platform !== 'all' || collFilter !== 'all'

  const resetFilters = () => {
    setKeyword('')
    setFilter('all')
    setPlatform('all')
    setCollFilter('all')
  }

  const renderCard = (doc: WorkspaceDocument) => {
    return (
      <div key={doc.id} className="lib-card">
        <button
          type="button"
          className="lib-card-main"
          onClick={() => navigate(`/library/${doc.id}`)}
        >
          <NoteCover
            id={doc.id}
            title={doc.title}
            platform={doc.platform}
            duration={doc.duration}
            coverUrl={doc.coverUrl}
          />
          <div className="lib-body">
            <div className="tt">{doc.title}</div>
            <div className="st">{cardStatText(doc)}</div>
          </div>
        </button>
        <div className="lib-actions">
          <span className="who">{formatDateTime(doc.createdAt).split(' ')[0]}</span>
          {(doc.collections || []).length > 0 && (
            <span className="coll-chips">
              {doc.collections!.map(c => (
                <button
                  key={c.id}
                  type="button"
                  className="coll-chip"
                  title={`筛选合集：${c.name}`}
                  onClick={() => setCollFilter(String(c.id))}
                >
                  {c.name}
                </button>
              ))}
            </span>
          )}
          <span className="act-group">
            <button
              type="button"
              className="pb-btn pb-btn-quiet pb-btn-sm"
              onClick={() => {
                setAssignDoc(doc)
                setAssignIds((doc.collections || []).map(c => c.id))
                setAssignNewName('')
              }}
            >
              归入合集…
            </button>
            <button
              type="button"
              className="pb-btn pb-btn-quiet pb-btn-sm"
              aria-pressed={doc.favorite}
              onClick={() => toggleFavorite(doc.id)}
            >
              {doc.favorite ? '已星标' : '星标'}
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
          </span>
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
            type="search"
            value={keyword}
            onChange={e => setKeyword(e.target.value)}
            placeholder="搜标题、来源、标签…"
            aria-label="搜索笔记"
          />
        </div>
        <div className="pb-seg" role="group" aria-label="筛选">
          {[
            { key: 'all' as const, label: '全部', count: counts.all },
            { key: 'star' as const, label: '星标', count: counts.star },
            { key: 'verbatim' as const, label: '有原文', count: counts.verbatim },
          ].map(item => (
            <button
              key={item.key}
              type="button"
              aria-pressed={filter === item.key}
              onClick={() => setFilter(item.key)}
            >
              {item.label} {item.count}
            </button>
          ))}
        </div>
        <select
          className="sort pf-sel"
          value={platform}
          onChange={e => setPlatform(e.target.value)}
          aria-label="按平台筛选"
        >
          <option value="all">平台：全部</option>
          {videoPlatforms.map(p => (
            <option key={p.value} value={p.value}>
              {p.label}
            </option>
          ))}
        </select>
        <select
          className="sort coll-sel"
          value={collFilter}
          onChange={e => {
            const v = e.target.value
            if (v === '__new__' || v === '__manage__') {
              setManageOpen(true)
              return
            }
            setCollFilter(v)
          }}
          aria-label="按合集筛选"
        >
          <option value="all">合集：全部</option>
          <option value="none">未归类</option>
          {collections.map(c => (
            <option key={c.id} value={String(c.id)}>
              {c.name}（{c.document_count ?? 0}）
            </option>
          ))}
          <option value="__sep__" disabled>
            ————
          </option>
          <option value="__new__">＋ 新建合集…</option>
          <option value="__manage__">管理合集…</option>
        </select>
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
      ) : visible.length === 0 ? (
        <div className="idle-card" style={{ marginTop: 24 }}>
          {isFiltering ? (
            <>
              <p className="pb-prose">没有匹配的笔记。</p>
              <p className="pb-caption">可以清除筛选条件，或去贴一条新链接。</p>
              <div style={{ marginTop: 14, display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                <button type="button" className="pb-btn pb-btn-outline" onClick={resetFilters}>
                  清除筛选
                </button>
                <button
                  type="button"
                  className="pb-btn pb-btn-quiet"
                  onClick={() => navigate('/inbox')}
                >
                  去生成
                </button>
              </div>
            </>
          ) : (
            <>
              <p className="pb-prose">还没有笔记。0 篇。</p>
              <p className="pb-caption">贴一条链接，整理完成后会出现在这里。</p>
              <div style={{ marginTop: 14 }}>
                <button
                  type="button"
                  className="pb-btn pb-btn-outline"
                  onClick={() => navigate('/inbox')}
                >
                  去生成
                </button>
              </div>
            </>
          )}
        </div>
      ) : isTimeSort ? (
        groups.map(group => (
          <section key={group.key}>
            <div className="section-head">
              <h2>{group.title}</h2>
              <span className="pb-micro">{group.items.length} 篇</span>
            </div>
            <div className="lib-grid">{group.items.map(renderCard)}</div>
          </section>
        ))
      ) : (
        <div className="lib-grid" style={{ marginTop: 20 }}>{visible.map(renderCard)}</div>
      )}

      {/* FR-25 · 归入合集弹窗：多选 + 内联新建 */}
      {assignDoc && (
        <div className="pb-modal-scrim" role="dialog" aria-modal="true" aria-label="归入合集" onClick={() => setAssignDoc(null)}>
          <div className="pb-modal" onClick={e => e.stopPropagation()}>
            <div className="pb-modal-head">
              <h2>把《{assignDoc.title}》归入合集</h2>
              <button type="button" className="pb-btn pb-btn-quiet pb-btn-sm" onClick={() => setAssignDoc(null)}>
                取消
              </button>
            </div>
            <div className="pb-modal-body">
              {collections.length === 0 && (
                <p className="pb-caption">还没有合集。在下面输入名字建一个，或先「完成」去工具行「管理合集…」。</p>
              )}
              <div className="coll-check-list">
                {collections.map(c => (
                  <label key={c.id} className="coll-check">
                    <input
                      type="checkbox"
                      checked={assignIds.includes(c.id)}
                      onChange={e => {
                        setAssignIds(prev => (e.target.checked ? [...prev, c.id] : prev.filter(id => id !== c.id)))
                      }}
                    />
                    <span>{c.name}</span>
                    <i className="pb-caption">{c.document_count ?? 0} 篇</i>
                  </label>
                ))}
              </div>
              <div className="coll-inline-new">
                <input
                  value={assignNewName}
                  onChange={e => setAssignNewName(e.target.value)}
                  placeholder="新建合集，如：行业案例"
                  maxLength={30}
                />
                <button
                  type="button"
                  className="pb-btn pb-btn-outline pb-btn-sm"
                  disabled={!assignNewName.trim()}
                  onClick={async () => {
                    try {
                      const created = await createCollection(assignNewName.trim())
                      setAssignIds(prev => [...prev, created.id])
                      setAssignNewName('')
                      await loadCollections()
                    } catch (error: any) {
                      toast.error(error?.msg || error?.message || '新建失败')
                    }
                  }}
                >
                  新建并勾选
                </button>
              </div>
            </div>
            <div className="pb-modal-foot">
              <button
                type="button"
                className="pb-btn pb-btn-solid pb-btn-sm"
                onClick={async () => {
                  try {
                    await setDocumentCollections(assignDoc.id, assignIds)
                    toast.success('已更新合集归属')
                    setAssignDoc(null)
                    await loadCollections()
                    await refreshDocuments({ page: 1, pageSize: 100 })
                  } catch (error: any) {
                    toast.error(error?.msg || error?.message || '保存失败')
                  }
                }}
              >
                完成
              </button>
            </div>
          </div>
        </div>
      )}

      {/* FR-25 · 管理合集弹窗：新建 / 重命名 / 删除（删除只解除归类，不删笔记） */}
      {manageOpen && (
        <div className="pb-modal-scrim" role="dialog" aria-modal="true" aria-label="管理合集" onClick={() => setManageOpen(false)}>
          <div className="pb-modal" onClick={e => e.stopPropagation()}>
            <div className="pb-modal-head">
              <h2>管理合集</h2>
              <button type="button" className="pb-btn pb-btn-quiet pb-btn-sm" onClick={() => setManageOpen(false)}>
                关闭
              </button>
            </div>
            <div className="pb-modal-body">
              <div className="coll-inline-new">
                <input
                  value={assignNewName}
                  onChange={e => setAssignNewName(e.target.value)}
                  placeholder="新合集名称"
                  maxLength={30}
                  onKeyDown={async e => {
                    if (e.key === 'Enter' && assignNewName.trim()) {
                      try {
                        await createCollection(assignNewName.trim())
                        setAssignNewName('')
                        await loadCollections()
                      } catch (error: any) {
                        toast.error(error?.msg || error?.message || '新建失败')
                      }
                    }
                  }}
                />
                <button
                  type="button"
                  className="pb-btn pb-btn-outline pb-btn-sm"
                  disabled={!assignNewName.trim()}
                  onClick={async () => {
                    try {
                      await createCollection(assignNewName.trim())
                      setAssignNewName('')
                      await loadCollections()
                    } catch (error: any) {
                      toast.error(error?.msg || error?.message || '新建失败')
                    }
                  }}
                >
                  ＋ 新建
                </button>
              </div>
              <div className="coll-manage-list">
                {collections.length === 0 && <p className="pb-caption">还没有合集。</p>}
                {collections.map(c => (
                  <div key={c.id} className="coll-manage-row">
                    {manageRename?.id === c.id ? (
                      <>
                        <input
                          value={manageRename.name}
                          onChange={e => setManageRename({ id: c.id, name: e.target.value })}
                          maxLength={30}
                          autoFocus
                        />
                        <button
                          type="button"
                          className="pb-btn pb-btn-solid pb-btn-sm"
                          disabled={!manageRename.name.trim()}
                          onClick={async () => {
                            try {
                              await updateCollection(c.id, { name: manageRename.name.trim() })
                              setManageRename(null)
                              await loadCollections()
                              await refreshDocuments({ page: 1, pageSize: 100 })
                            } catch (error: any) {
                              toast.error(error?.msg || error?.message || '重命名失败')
                            }
                          }}
                        >
                          保存
                        </button>
                        <button type="button" className="pb-btn pb-btn-quiet pb-btn-sm" onClick={() => setManageRename(null)}>
                          取消
                        </button>
                      </>
                    ) : (
                      <>
                        <span className="name">{c.name}</span>
                        <i className="pb-caption">{c.document_count ?? 0} 篇</i>
                        <button
                          type="button"
                          className="pb-btn pb-btn-quiet pb-btn-sm"
                          onClick={() => setManageRename({ id: c.id, name: c.name })}
                        >
                          重命名
                        </button>
                        <button
                          type="button"
                          className="pb-btn pb-btn-quiet pb-btn-sm"
                          onClick={async () => {
                            if (!window.confirm(`删除合集「${c.name}」？只解除归类，不删笔记。`)) return
                            try {
                              await deleteCollection(c.id)
                              if (collFilter === String(c.id)) setCollFilter('all')
                              await loadCollections()
                              await refreshDocuments({ page: 1, pageSize: 100 })
                            } catch (error: any) {
                              toast.error(error?.msg || error?.message || '删除失败')
                            }
                          }}
                        >
                          删除
                        </button>
                      </>
                    )}
                  </div>
                ))}
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

export default LibraryPage
