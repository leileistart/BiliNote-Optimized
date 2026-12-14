import { FC, useEffect, useMemo, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import {
  CalendarRange,
  LayoutGrid,
  List as ListIcon,
  Loader2,
  RefreshCw,
  Search,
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
import { formatDateTime, formatDuration, platformLabel } from '@/lib/workspace'
import { videoPlatforms } from '@/constant/note'
import type { FilterRange, WorkspaceDocument } from '@/types/workspace'
import {
  EmptyState,
  ErrorBlock,
  LoadingBlock,
  PageShell,
  PlatformBadge,
} from './components/shared'

type ViewMode = 'card' | 'list'

const VIEW_KEY = 'bilinote-library-view'
const PAGE_SIZE = 12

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
      'rounded-full bg-background/90 p-1.5 shadow-xs transition-colors hover:bg-background',
      active ? 'text-amber-500' : 'text-muted-foreground',
      className,
    )}
  >
    <Star className={cn('h-4 w-4', active && 'fill-amber-400')} />
  </button>
)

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
  const [range, setRange] = useState<FilterRange>('all')
  const [favoriteOnly, setFavoriteOnly] = useState(false)
  const [page, setPage] = useState(1)

  useEffect(() => {
    setKeyword(keywordParam)
    setPage(1)
  }, [keywordParam])

  useEffect(() => {
    const timer = setTimeout(() => {
      setDebouncedKeyword(keyword)
      setPage(1)
    }, 300)
    return () => clearTimeout(timer)
  }, [keyword])

  useEffect(() => {
    refreshDocuments({
      page,
      pageSize: PAGE_SIZE,
      keyword: debouncedKeyword.trim() || undefined,
      platform: platform === 'all' ? undefined : platform,
      favorite: favoriteOnly ? true : undefined,
      range,
    })
  }, [page, debouncedKeyword, platform, favoriteOnly, range, refreshDocuments])

  const changeView = (next: ViewMode) => {
    setView(next)
    localStorage.setItem(VIEW_KEY, next)
  }

  const totalPages = Math.max(1, Math.ceil(documentsTotal / PAGE_SIZE))
  const hasFilters = Boolean(debouncedKeyword || platform !== 'all' || range !== 'all' || favoriteOnly)

  const subtitle = useMemo(() => {
    if (documentsLoading) return '正在加载…'
    return `${documentsTotal} 篇笔记${hasFilters ? '（已筛选）' : ''}`
  }, [documentsLoading, documentsTotal, hasFilters])

  return (
    <PageShell
      title="笔记库"
      description={subtitle}
      actions={
        <>
          <Button
            variant="outline"
            size="sm"
            onClick={() => refreshDocuments({ page })}
            disabled={documentsLoading}
          >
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
      {/* 筛选栏 */}
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <div className="relative min-w-[180px] flex-1">
          <Search className="text-muted-foreground pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2" />
          <Input
            value={keyword}
            onChange={e => setKeyword(e.target.value)}
            placeholder="搜索标题、摘要、标签…"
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
          <SelectTrigger className="w-[130px]">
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
          value={range}
          onValueChange={value => {
            setRange(value as FilterRange)
            setPage(1)
          }}
        >
          <SelectTrigger className="w-[130px]">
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
          <Button
            variant="ghost"
            size="sm"
            onClick={() => {
              setKeyword('')
              setPlatform('all')
              setRange('all')
              setFavoriteOnly(false)
              setPage(1)
            }}
          >
            清除筛选
          </Button>
        )}
      </div>

      {documentError && documents.length === 0 ? (
        <ErrorBlock message={documentError} onRetry={() => refreshDocuments({ page })} />
      ) : documentsLoading && documents.length === 0 ? (
        <LoadingBlock text="正在加载笔记库…" />
      ) : documents.length === 0 ? (
        <EmptyState
          title={hasFilters ? '没有符合条件的笔记' : '笔记库还是空的'}
          description={
            serverAvailable === false
              ? '后端工作台接口未就绪，且本地没有可展示的笔记缓存。完成一次生成后，旧版历史会自动出现在这里。'
              : '在收件箱提交一个视频，生成完成后笔记会自动进入笔记库。'
          }
          action={
            !hasFilters ? (
              <Button size="sm" onClick={() => navigate('/inbox')}>
                去收件箱
              </Button>
            ) : undefined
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
                <div className="absolute left-2 top-2">
                  <PlatformBadge platform={doc.platform} />
                </div>
              </div>
              <div className="flex flex-1 flex-col p-3">
                <h3 className="line-clamp-2 text-sm font-medium">{doc.title}</h3>
                <p className="text-muted-foreground mt-1 line-clamp-2 flex-1 text-xs">
                  {doc.summary || '暂无摘要'}
                </p>
                <div className="text-muted-foreground mt-2 flex items-center gap-2 text-[11px]">
                  <span>{formatDateTime(doc.createdAt)}</span>
                  {doc.duration ? <span>· {formatDuration(doc.duration)}</span> : null}
                  <button
                    type="button"
                    className="hover:text-destructive ml-auto"
                    onClick={e => {
                      e.stopPropagation()
                      if (window.confirm(`确定删除《${doc.title}》吗？`)) removeDocument(doc.id)
                    }}
                    title="删除"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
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
              </div>
              <div className="text-muted-foreground hidden shrink-0 items-center gap-3 text-[11px] sm:flex">
                <PlatformBadge platform={doc.platform} />
                <span className="w-28 text-right">{formatDateTime(doc.createdAt)}</span>
                {doc.duration ? <span className="w-12 text-right">{formatDuration(doc.duration)}</span> : null}
              </div>
              <FavoriteButton active={doc.favorite} onClick={() => toggleFavorite(doc.id)} />
              <button
                type="button"
                className="text-muted-foreground hover:text-destructive shrink-0 p-1"
                onClick={e => {
                  e.stopPropagation()
                  if (window.confirm(`确定删除《${doc.title}》吗？`)) removeDocument(doc.id)
                }}
                title="删除"
              >
                <Trash2 className="h-4 w-4" />
              </button>
            </div>
          ))}
        </div>
      )}

      {documents.length > 0 && totalPages > 1 && (
        <div className="mt-4 flex items-center justify-center gap-3 text-xs">
          <Button variant="outline" size="sm" disabled={page <= 1} onClick={() => setPage(p => p - 1)}>
            上一页
          </Button>
          <span className="text-muted-foreground tabular-nums">
            {page} / {totalPages}
          </span>
          <Button
            variant="outline"
            size="sm"
            disabled={page >= totalPages}
            onClick={() => setPage(p => p + 1)}
          >
            下一页
          </Button>
        </div>
      )}
    </PageShell>
  )
}

export default LibraryPage
