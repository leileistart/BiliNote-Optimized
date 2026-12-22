import { FC, ReactNode, useEffect, useRef, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import {
  ArrowUpDown,
  CalendarClock,
  CalendarRange,
  Clock3,
  FileText,
  LayoutGrid,
  List as ListIcon,
  Loader2,
  RefreshCw,
  Search,
  SearchX,
  Star,
  Trash2,
} from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { cn } from '@/lib/utils'
import { useWorkspaceStore } from '@/store/workspaceStore'
import {
  formatDateTime,
  formatDuration,
  platformLabel,
} from '@/lib/workspace'
import { verbatimLibraryState } from '@/lib/verbatim'
import {
  noteDepths,
  noteDepthLabel,
  noteStyleTypeLabel,
  noteStyleTypes,
  resolveNoteStyleMeta,
  videoPlatforms,
} from '@/constant/note'
import type { DocumentSort, FilterRange, WorkspaceDocument } from '@/types/workspace'
import {
  EmptyState,
  ErrorBlock,
  LoadingBlock,
  PageShell,
  PlatformBadge,
} from './components/shared'

type ViewMode = 'card' | 'list'
type SortKey = 'newest' | 'oldest' | 'longest' | 'shortest'

const VIEW_KEY = 'bilinote-library-view'
const PAGE_SIZE = 12

const SORT_OPTIONS: Array<{ value: SortKey; label: string }> = [
  { value: 'newest', label: '最新生成' },
  { value: 'oldest', label: '最早生成' },
  { value: 'longest', label: '时长最长' },
  { value: 'shortest', label: '时长最短' },
]

/** 前端排序选项 → 后端 /api/documents?sort= 取值 */
const SORT_PARAM: Record<SortKey, DocumentSort> = {
  newest: 'created_desc',
  oldest: 'created_asc',
  longest: 'duration_desc',
  shortest: 'duration_asc',
}

const API_BASE = ((import.meta.env.VITE_API_BASE_URL as string | undefined) || '/api').replace(/\/$/, '')

const coverSrc = (doc: WorkspaceDocument) => {
  if (!doc.coverUrl) return ''
  if (doc.platform === 'local' || doc.coverUrl.startsWith('data:')) return doc.coverUrl
  if (doc.coverUrl.startsWith('/')) return `${API_BASE}${doc.coverUrl}`
  return `${API_BASE}/image_proxy?url=${encodeURIComponent(doc.coverUrl)}`
}

const Cover: FC<{ doc: WorkspaceDocument; className?: string }> = ({ doc, className }) => {
  const src = coverSrc(doc)
  const [failed, setFailed] = useState(false)
  if (!src || failed) {
    return (
      <div
        className={cn(
          'bg-muted text-muted-foreground flex items-center justify-center text-xs',
          className,
        )}
      >
        {platformLabel(doc.platform)}
      </div>
    )
  }
  return (
    <img
      src={src}
      alt={doc.title}
      loading="lazy"
      onError={() => setFailed(true)}
      className={cn('object-cover', className)}
    />
  )
}

const FavoriteButton: FC<{ active: boolean; onClick: () => void; className?: string }> = ({
  active,
  onClick,
  className,
}) => (
  <button
    type="button"
    title={active ? '取消收藏' : '收藏'}
    onClick={e => {
      e.stopPropagation()
      onClick()
    }}
    className={cn(
      'bg-background/90 hover:bg-background rounded-full p-1.5 shadow-xs transition-colors',
      active ? 'text-amber-500' : 'text-muted-foreground',
      className,
    )}
  >
    <Star className={cn('h-4 w-4', active && 'fill-amber-400')} />
  </button>
)

const MetaChip: FC<{ icon?: ReactNode; children: ReactNode; className?: string }> = ({
  icon,
  children,
  className,
}) => (
  <span
    className={cn(
      'inline-flex shrink-0 items-center gap-1 rounded-md px-1.5 py-0.5 text-[11px] font-medium',
      className || 'bg-muted text-muted-foreground',
    )}
  >
    {icon}
    {children}
  </span>
)

/** 与阅读页顶部信息条保持同一组字段：类型 · 深度、平台、时长、生成时间、状态。 */
const DocMeta: FC<{ doc: WorkspaceDocument; className?: string; trailing?: ReactNode }> = ({
  doc,
  className,
  trailing,
}) => {
  const meta = resolveNoteStyleMeta({
    note_style_type: doc.noteStyleType,
    note_depth: doc.noteDepth,
    style: doc.style,
  })
  const styleText = meta.explicit
    ? [noteStyleTypeLabel(meta.noteStyleType), noteDepthLabel(meta.noteDepth)]
        .filter(Boolean)
        .join(' · ')
    : ''
  const durationText = formatDuration(doc.duration)
  // 笔记库列表展示「原文」状态：有原文 / 部分降级 / 失败 / 无原文
  const verbatimState = verbatimLibraryState(doc.verbatimStatus, doc.hasVerbatim)

  return (
    <div className={cn('text-muted-foreground flex flex-wrap items-center gap-1.5', className)}>
      {styleText && (
        <MetaChip icon={<FileText className="h-3 w-3" />}>{styleText}</MetaChip>
      )}
      <PlatformBadge platform={doc.platform} />
      {durationText && (
        <MetaChip icon={<Clock3 className="h-3 w-3" />} className="bg-muted/60 text-muted-foreground">
          {durationText}
        </MetaChip>
      )}
      <span className="inline-flex shrink-0 items-center gap-1 text-[11px]">
        <CalendarClock className="h-3 w-3" />
        {formatDateTime(doc.createdAt)}
      </span>
      <span
        className={cn(
          'inline-flex shrink-0 items-center rounded px-1.5 py-0.5 text-[11px] font-medium',
          verbatimState.className,
        )}
        title={
          verbatimState.key === 'ok'
            ? '可直接查看书面原文'
            : verbatimState.key === 'partial'
              ? '书面原文已生成，部分段落为轻度清洗兜底'
              : verbatimState.key === 'failed'
                ? '书面原文生成失败，可进详情页重试'
                : '这篇笔记没有书面原文（或本次未生成）'
        }
      >
        {verbatimState.label}
      </span>
      {trailing}
    </div>
  )
}

/** 切换筛选 / 翻页时的占位骨架：不展示上一个条件的结果，避免旧数据闪现 */
const LibrarySkeleton: FC<{ view: ViewMode }> = ({ view }) => {
  if (view === 'list') {
    return (
      <div className="overflow-hidden rounded-xl border border-border" aria-busy="true">
        {Array.from({ length: 6 }).map((_, index) => (
          <div
            key={index}
            className={cn(
              'flex items-center gap-3 px-3 py-2.5',
              index !== 0 && 'border-t border-border',
            )}
          >
            <div className="bg-muted h-12 w-20 shrink-0 animate-pulse rounded-md" />
            <div className="min-w-0 flex-1 space-y-2">
              <div className="bg-muted h-3.5 w-1/2 animate-pulse rounded" />
              <div className="bg-muted h-3 w-3/4 animate-pulse rounded" />
            </div>
          </div>
        ))}
      </div>
    )
  }
  return (
    <div
      className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3"
      aria-busy="true"
    >
      {Array.from({ length: 6 }).map((_, index) => (
        <div key={index} className="overflow-hidden rounded-xl border border-border">
          <div className="bg-muted aspect-video w-full animate-pulse" />
          <div className="space-y-2 p-3">
            <div className="bg-muted h-4 w-3/4 animate-pulse rounded" />
            <div className="bg-muted h-3 w-full animate-pulse rounded" />
            <div className="bg-muted h-3 w-2/3 animate-pulse rounded" />
          </div>
        </div>
      ))}
    </div>
  )
}

const LibraryPage: FC = () => {
  const navigate = useNavigate()
  const [searchParams] = useSearchParams()
  const keywordParam = searchParams.get('keyword') || ''

  const documents = useWorkspaceStore(state => state.documents)
  const documentsTotal = useWorkspaceStore(state => state.documentsTotal)
  const documentsLoading = useWorkspaceStore(state => state.documentsLoading)
  const documentError = useWorkspaceStore(state => state.documentError)
  const serverAvailable = useWorkspaceStore(state => state.serverAvailable)
  const refreshDocuments = useWorkspaceStore(state => state.refreshDocuments)
  const toggleFavorite = useWorkspaceStore(state => state.toggleFavorite)
  const removeDocument = useWorkspaceStore(state => state.removeDocument)

  const [view, setView] = useState<ViewMode>(() => {
    const saved = localStorage.getItem(VIEW_KEY)
    return saved === 'list' ? 'list' : 'card'
  })
  const [keyword, setKeyword] = useState(keywordParam)
  const [debouncedKeyword, setDebouncedKeyword] = useState(keywordParam)
  const [platform, setPlatform] = useState('all')
  const [noteType, setNoteType] = useState('all')
  const [depth, setDepth] = useState('all')
  const [sort, setSort] = useState<SortKey>('newest')
  const [range, setRange] = useState<FilterRange>('all')
  const [favoriteOnly, setFavoriteOnly] = useState(false)
  const [page, setPage] = useState(1)

  useEffect(() => {
    setKeyword(keywordParam)
    setDebouncedKeyword(keywordParam)
  }, [keywordParam])

  useEffect(() => {
    const timer = setTimeout(() => setDebouncedKeyword(keyword), 300)
    return () => clearTimeout(timer)
  }, [keyword])

  // 筛选 / 搜索 / 排序 / 时间范围全部交给服务端，页码与总数也以接口返回为准
  const filtersKey = [
    debouncedKeyword,
    platform,
    noteType,
    depth,
    sort,
    range,
    favoriteOnly,
  ].join('|')
  const prevFiltersKey = useRef(filtersKey)

  useEffect(() => {
    const filtersChanged = prevFiltersKey.current !== filtersKey
    prevFiltersKey.current = filtersKey
    // 条件变化时先回到第 1 页，由下一次渲染带着 page=1 发起请求，避免多打一次旧页码
    if (filtersChanged && page !== 1) {
      setPage(1)
      return
    }
    refreshDocuments({
      page,
      pageSize: PAGE_SIZE,
      keyword: debouncedKeyword.trim() || undefined,
      platform: platform === 'all' ? undefined : platform,
      noteStyleType: noteType === 'all' ? undefined : noteType,
      noteDepth: depth === 'all' ? undefined : depth,
      favorite: favoriteOnly ? true : undefined,
      range,
      sort: SORT_PARAM[sort],
    })
  }, [
    filtersKey,
    page,
    debouncedKeyword,
    platform,
    noteType,
    depth,
    sort,
    range,
    favoriteOnly,
    refreshDocuments,
  ])

  const reload = () => refreshDocuments({ page })

  const changeView = (next: ViewMode) => {
    setView(next)
    localStorage.setItem(VIEW_KEY, next)
  }

  const hasFilters = Boolean(
    debouncedKeyword.trim() ||
      platform !== 'all' ||
      noteType !== 'all' ||
      depth !== 'all' ||
      range !== 'all' ||
      favoriteOnly,
  )

  const totalPages = Math.max(1, Math.ceil(documentsTotal / PAGE_SIZE))
  const currentPage = Math.min(page, totalPages)

  const subtitle = documentsLoading
    ? '正在加载…'
    : hasFilters
      ? `${documentsTotal} 篇笔记（已筛选）`
      : `${documentsTotal} 篇笔记`

  const activeFilterText = [
    debouncedKeyword.trim() ? `关键词「${debouncedKeyword.trim()}」` : '',
    platform === 'all' ? '' : platformLabel(platform),
    noteType === 'all' ? '' : noteStyleTypeLabel(noteType),
    depth === 'all' ? '' : noteDepthLabel(depth),
    range === 'today' ? '今天' : range === '7d' ? '近 7 天' : range === '30d' ? '近 30 天' : '',
    favoriteOnly ? '仅收藏' : '',
  ]
    .filter(Boolean)
    .join(' · ')

  const clearFilters = () => {
    setKeyword('')
    setDebouncedKeyword('')
    setPlatform('all')
    setNoteType('all')
    setDepth('all')
    setRange('all')
    setFavoriteOnly(false)
    setSort('newest')
    setPage(1)
    if (keywordParam) navigate('/library', { replace: true })
  }

  const deleteDoc = async (doc: WorkspaceDocument) => {
    if (!window.confirm(`确定删除《${doc.title}》吗？`)) return
    await removeDocument(doc.id)
    // 删掉当前页最后一条时回到上一页，避免停留在空页
    if (documents.length === 1 && page > 1) setPage(prev => Math.max(1, prev - 1))
  }

  return (
    <PageShell
      title="笔记库"
      description={subtitle}
      actions={
        <>
          <Button variant="outline" size="sm" onClick={reload} disabled={documentsLoading}>
            {documentsLoading ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <RefreshCw className="h-4 w-4" />
            )}
            刷新
          </Button>
          <div className="bg-muted flex items-center rounded-md p-0.5">
            <button
              type="button"
              onClick={() => changeView('card')}
              className={cn(
                'rounded px-2 py-1.5 transition-colors',
                view === 'card' ? 'bg-background shadow-xs' : 'text-muted-foreground',
              )}
              title="卡片视图"
            >
              <LayoutGrid className="h-4 w-4" />
            </button>
            <button
              type="button"
              onClick={() => changeView('list')}
              className={cn(
                'rounded px-2 py-1.5 transition-colors',
                view === 'list' ? 'bg-background shadow-xs' : 'text-muted-foreground',
              )}
              title="列表视图"
            >
              <ListIcon className="h-4 w-4" />
            </button>
          </div>
        </>
      }
    >
      {/* 筛选栏：搜索 / 平台 / 类型 / 深度 / 时间 / 排序 */}
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <div className="relative w-full min-w-[180px] sm:w-auto sm:flex-1">
          <Search className="text-muted-foreground pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2" />
          <Input
            value={keyword}
            onChange={e => setKeyword(e.target.value)}
            placeholder="搜索标题、来源、标签…"
            className="pl-9"
          />
        </div>

        <Select
          value={platform}
          onValueChange={value => {
            setPlatform(value)
            setPage(1)
          }}
        >
          <SelectTrigger className="w-[128px]">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="all">全部平台</SelectItem>
            {videoPlatforms.map(p => (
              <SelectItem key={p.value} value={p.value}>
                {p.label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>

        <Select
          value={noteType}
          onValueChange={value => {
            setNoteType(value)
            setPage(1)
          }}
        >
          <SelectTrigger className="w-[130px]">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="all">全部类型</SelectItem>
            {noteStyleTypes.map(item => (
              <SelectItem key={item.value} value={item.value}>
                {item.label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>

        <Select
          value={depth}
          onValueChange={value => {
            setDepth(value)
            setPage(1)
          }}
        >
          <SelectTrigger className="w-[120px]">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="all">全部深度</SelectItem>
            {noteDepths.map(item => (
              <SelectItem key={item.value} value={item.value}>
                {item.label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>

        <Select
          value={range}
          onValueChange={value => {
            setRange(value as FilterRange)
            setPage(1)
          }}
        >
          <SelectTrigger className="w-[132px]">
            <CalendarRange className="h-3.5 w-3.5" />
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="all">全部时间</SelectItem>
            <SelectItem value="today">今天</SelectItem>
            <SelectItem value="7d">近 7 天</SelectItem>
            <SelectItem value="30d">近 30 天</SelectItem>
          </SelectContent>
        </Select>

        <Select
          value={sort}
          onValueChange={value => {
            setSort(value as SortKey)
            setPage(1)
          }}
        >
          <SelectTrigger className="w-[134px]">
            <ArrowUpDown className="h-3.5 w-3.5" />
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {SORT_OPTIONS.map(item => (
              <SelectItem key={item.value} value={item.value}>
                {item.label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>

        <Button
          variant={favoriteOnly ? 'default' : 'outline'}
          size="sm"
          onClick={() => {
            setFavoriteOnly(value => !value)
            setPage(1)
          }}
        >
          <Star className={cn('h-4 w-4', favoriteOnly && 'fill-current')} />
          仅收藏
        </Button>

        {hasFilters && (
          <Button variant="ghost" size="sm" onClick={clearFilters}>
            清除筛选
          </Button>
        )}
      </div>

      {!hasFilters && documentError && documents.length === 0 ? (
        <ErrorBlock message={documentError} onRetry={reload} />
      ) : documentsLoading ? (
        documents.length === 0 ? (
          <LoadingBlock text="正在加载笔记库…" />
        ) : (
          <LibrarySkeleton view={view} />
        )
      ) : documentsTotal === 0 ? (
        <EmptyState
          icon={hasFilters ? <SearchX className="h-6 w-6" /> : undefined}
          title={hasFilters ? '没有符合条件的笔记' : '笔记库还是空的'}
          description={
            hasFilters
              ? `当前筛选：${activeFilterText}。换个关键词，或清除筛选重新看看。`
              : serverAvailable === false
                ? '暂时读不到笔记库数据，本地也没有可展示的缓存。完成一次生成后，笔记会自动出现在这里。'
                : '在工作台提交一个视频，生成完成后笔记会自动进入笔记库。'
          }
          action={
            hasFilters ? (
              <Button size="sm" variant="outline" onClick={clearFilters}>
                清除筛选
              </Button>
            ) : (
              <Button size="sm" onClick={() => navigate('/inbox')}>
                去工作台开始
              </Button>
            )
          }
        />
      ) : view === 'card' ? (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {documents.map(doc => (
            <article
              key={doc.id}
              onClick={() => navigate(`/library/${doc.id}`)}
              className="bg-card hover:border-primary/50 group flex cursor-pointer flex-col overflow-hidden rounded-xl border border-border shadow-xs transition-colors"
            >
              <div className="bg-muted relative aspect-video w-full overflow-hidden">
                <Cover doc={doc} className="h-full w-full transition-transform duration-300 group-hover:scale-[1.02]" />
                <FavoriteButton
                  active={doc.favorite}
                  onClick={() => toggleFavorite(doc.id)}
                  className="absolute right-2 top-2"
                />
              </div>
              <div className="flex flex-1 flex-col p-3">
                <h3 className="line-clamp-2 text-sm font-medium">{doc.title}</h3>
                <p className="text-muted-foreground mt-1 line-clamp-2 flex-1 text-xs">
                  {doc.summary || '暂无摘要'}
                </p>
                <DocMeta
                  doc={doc}
                  className="mt-2"
                  trailing={
                    <button
                      type="button"
                      className="text-muted-foreground hover:text-destructive ml-auto shrink-0 p-1"
                      onClick={e => {
                        e.stopPropagation()
                        deleteDoc(doc)
                      }}
                      title="删除"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  }
                />
              </div>
            </article>
          ))}
        </div>
      ) : (
        <div className="overflow-hidden rounded-xl border border-border">
          {documents.map((doc, index) => (
            <div
              key={doc.id}
              onClick={() => navigate(`/library/${doc.id}`)}
              className={cn(
                'hover:bg-accent/50 flex cursor-pointer items-center gap-3 px-3 py-2.5 transition-colors',
                index !== 0 && 'border-t border-border',
              )}
            >
              <Cover doc={doc} className="h-12 w-20 shrink-0 rounded-md" />
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm font-medium">{doc.title}</p>
                <p className="text-muted-foreground mt-0.5 line-clamp-1 text-xs">
                  {doc.summary || '暂无摘要'}
                </p>
                <DocMeta doc={doc} className="mt-1 lg:hidden" />
              </div>
              <DocMeta doc={doc} className="hidden shrink-0 items-center gap-2 lg:flex" />
              <FavoriteButton active={doc.favorite} onClick={() => toggleFavorite(doc.id)} />
              <button
                type="button"
                className="text-muted-foreground hover:text-destructive shrink-0 p-1"
                onClick={e => {
                  e.stopPropagation()
                  deleteDoc(doc)
                }}
                title="删除"
              >
                <Trash2 className="h-4 w-4" />
              </button>
            </div>
          ))}
        </div>
      )}

      {!documentsLoading && documentsTotal > 0 && totalPages > 1 && (
        <div className="mt-4 flex items-center justify-center gap-3 text-xs">
          <Button
            variant="outline"
            size="sm"
            disabled={currentPage <= 1}
            onClick={() => setPage(p => Math.max(1, p - 1))}
          >
            上一页
          </Button>
          <span className="text-muted-foreground tabular-nums">
            {currentPage} / {totalPages}
          </span>
          <Button
            variant="outline"
            size="sm"
            disabled={currentPage >= totalPages}
            onClick={() => setPage(p => Math.min(totalPages, p + 1))}
          >
            下一页
          </Button>
        </div>
      )}
    </PageShell>
  )
}

export default LibraryPage
