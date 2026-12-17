import { FC, ReactNode, useEffect, useMemo, useState } from 'react'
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
  rangeToDates,
  statusClass,
} from '@/lib/workspace'
import {
  noteDepths,
  noteDepthLabel,
  noteStyleTypeLabel,
  noteStyleTypes,
  resolveNoteStyleMeta,
  videoPlatforms,
} from '@/constant/note'
import { statusText } from '@/lib/taskPhases'
import type { FilterRange, WorkspaceDocument } from '@/types/workspace'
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
/** 类型 / 深度后端暂不支持，先取一页最大数据在前端筛选；超过 100 篇时按最新 100 篇处理 */
const FETCH_SIZE = 100

const SORT_OPTIONS: Array<{ value: SortKey; label: string }> = [
  { value: 'newest', label: '最新生成' },
  { value: 'oldest', label: '最早生成' },
  { value: 'longest', label: '时长最长' },
  { value: 'shortest', label: '时长最短' },
]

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
          statusClass('success'),
        )}
      >
        {statusText('SUCCESS')}
      </span>
      {trailing}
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

  // 服务端只负责平台 / 收藏 / 时间这些它能理解的筛选；关键词、类型、深度与排序在下方做
  const reload = () =>
    refreshDocuments({
      page: 1,
      pageSize: FETCH_SIZE,
      keyword: undefined,
      platform: platform === 'all' ? undefined : platform,
      favorite: favoriteOnly ? true : undefined,
      range,
    })

  useEffect(() => {
    reload()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [platform, favoriteOnly, range, refreshDocuments])

  // 任一筛选或排序变化都回到第一页，避免停在越界页码
  useEffect(() => {
    setPage(1)
  }, [debouncedKeyword, platform, noteType, depth, favoriteOnly, range, sort])

  const changeView = (next: ViewMode) => {
    setView(next)
    localStorage.setItem(VIEW_KEY, next)
  }

  const decorated = useMemo(
    () =>
      documents.map(doc => ({
        doc,
        meta: resolveNoteStyleMeta({
          note_style_type: doc.noteStyleType,
          note_depth: doc.noteDepth,
          style: doc.style,
        }),
      })),
    [documents],
  )

  const rangeStart = useMemo(() => {
    const { startDate } = rangeToDates(range)
    return startDate ? new Date(startDate).getTime() : null
  }, [range])

  const filteredDocs = useMemo(() => {
    const query = debouncedKeyword.trim().toLowerCase()
    const list = decorated
      .filter(({ doc, meta }) => {
        if (query) {
          const haystack = [doc.title, platformLabel(doc.platform), doc.platform, ...doc.tags]
            .join(' ')
            .toLowerCase()
          if (!haystack.includes(query)) return false
        }
        if (platform !== 'all' && doc.platform !== platform) return false
        if (noteType !== 'all' && meta.noteStyleType !== noteType) return false
        if (depth !== 'all' && meta.noteDepth !== depth) return false
        if (favoriteOnly && !doc.favorite) return false
        if (rangeStart !== null) {
          const created = new Date(doc.createdAt).getTime()
          if (!Number.isNaN(created) && created < rangeStart) return false
        }
        return true
      })
      .map(item => item.doc)

    const time = (doc: WorkspaceDocument) => {
      const value = new Date(doc.createdAt).getTime()
      return Number.isNaN(value) ? 0 : value
    }
    const duration = (doc: WorkspaceDocument) => doc.duration || 0

    return list.sort((a, b) => {
      if (sort === 'newest') return time(b) - time(a)
      if (sort === 'oldest') return time(a) - time(b)
      const da = duration(a)
      const db = duration(b)
      // 没有时长的笔记在两个方向下都排在最后
      if (!da && !db) return time(b) - time(a)
      if (!da) return 1
      if (!db) return -1
      return sort === 'longest' ? db - da : da - db
    })
  }, [decorated, debouncedKeyword, platform, noteType, depth, favoriteOnly, rangeStart, sort])

  const hasFilters = Boolean(
    debouncedKeyword.trim() ||
      platform !== 'all' ||
      noteType !== 'all' ||
      depth !== 'all' ||
      range !== 'all' ||
      favoriteOnly,
  )

  const totalPages = Math.max(1, Math.ceil(filteredDocs.length / PAGE_SIZE))
  const currentPage = Math.min(page, totalPages)
  const pageDocs = filteredDocs.slice((currentPage - 1) * PAGE_SIZE, currentPage * PAGE_SIZE)

  const subtitle = documentsLoading && documents.length === 0
    ? '正在加载…'
    : hasFilters
      ? `${filteredDocs.length} 篇笔记（已筛选）`
      : `${Math.max(documentsTotal, documents.length)} 篇笔记`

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

  const deleteDoc = (doc: WorkspaceDocument) => {
    if (window.confirm(`确定删除《${doc.title}》吗？`)) removeDocument(doc.id)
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
            placeholder="搜索标题、来源平台…"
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
      ) : documentsLoading && documents.length === 0 ? (
        <LoadingBlock text="正在加载笔记库…" />
      ) : filteredDocs.length === 0 ? (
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
          {pageDocs.map(doc => (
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
          {pageDocs.map((doc, index) => (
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

      {filteredDocs.length > 0 && totalPages > 1 && (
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
