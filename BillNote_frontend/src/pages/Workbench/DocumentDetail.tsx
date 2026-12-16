import { FC, useEffect, useMemo, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { ArrowLeft, Loader2, Star, Trash2 } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'
import { useWorkspaceStore } from '@/store/workspaceStore'
import { documentToViewTask, formatDateTime, platformLabel } from '@/lib/workspace'
import { mediaTypeLabel, noteDepthLabel, noteStyleTypeLabel, resolveNoteStyleMeta } from '@/constant/note.ts'
import MarkdownViewer from '@/pages/HomePage/components/MarkdownViewer'
import type { WorkspaceDocument } from '@/types/workspace'

const DocumentDetailPage: FC = () => {
  const { id = '' } = useParams()
  const navigate = useNavigate()
  const getDocumentById = useWorkspaceStore(state => state.getDocumentById)
  const toggleFavorite = useWorkspaceStore(state => state.toggleFavorite)
  const removeDocument = useWorkspaceStore(state => state.removeDocument)

  const [doc, setDoc] = useState<WorkspaceDocument | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setError(null)
    getDocumentById(id)
      .then(result => {
        if (cancelled) return
        if (!result) {
          setError('没有找到这篇笔记，可能已被删除或尚未同步到本地。')
        } else {
          setDoc(result)
        }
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

  const viewTask = useMemo(() => (doc ? documentToViewTask(doc) : null), [doc])
  const styleMeta = useMemo(
    () =>
      resolveNoteStyleMeta({
        note_style_type: doc?.noteStyleType,
        note_depth: doc?.noteDepth,
        style: doc?.style,
      }),
    [doc?.noteStyleType, doc?.noteDepth, doc?.style],
  )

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

  return (
    <div className="flex h-full flex-col overflow-hidden">
      <div className="flex h-12 shrink-0 items-center gap-2 border-b border-border px-3">
        <Button variant="ghost" size="sm" className="h-8 px-2" onClick={() => navigate('/library')}>
          <ArrowLeft className="h-4 w-4" />
          笔记库
        </Button>
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-medium">{doc?.title || '笔记详情'}</p>
          {doc && (
            <p className="text-muted-foreground text-[11px]">
              {platformLabel(doc.platform)} · {formatDateTime(doc.createdAt)}
              {mediaTypeLabel(doc.mediaType) ? ` · ${mediaTypeLabel(doc.mediaType)}` : ''}
              {styleMeta.explicit
                ? ` · ${noteStyleTypeLabel(styleMeta.noteStyleType)} · ${noteDepthLabel(styleMeta.noteDepth)}`
                : ''}
              {doc.source === 'local' ? ' · 本地历史' : ''}
            </p>
          )}
        </div>
        {doc && (
          <>
            <Button
              variant="ghost"
              size="sm"
              className={cn('h-8 px-2', doc.favorite && 'text-amber-500')}
              onClick={handleFavorite}
              title={doc.favorite ? '取消收藏' : '收藏'}
            >
              <Star className={cn('h-4 w-4', doc.favorite && 'fill-amber-400')} />
            </Button>
            <Button
              variant="ghost"
              size="sm"
              className="text-muted-foreground hover:text-destructive h-8 px-2"
              onClick={handleDelete}
              title="删除"
            >
              <Trash2 className="h-4 w-4" />
            </Button>
          </>
        )}
      </div>

      <div className="min-h-0 flex-1 overflow-hidden">
        {loading ? (
          <div className="text-muted-foreground flex h-full items-center justify-center gap-2 text-sm">
            <Loader2 className="h-4 w-4 animate-spin" />
            正在加载笔记…
          </div>
        ) : error ? (
          <div className="flex h-full flex-col items-center justify-center gap-3 px-6 text-center">
            <p className="text-muted-foreground text-sm">{error}</p>
            <div className="flex gap-2">
              <Button size="sm" variant="outline" onClick={() => navigate('/library')}>
                返回笔记库
              </Button>
              <Button size="sm" onClick={() => window.location.reload()}>
                重试
              </Button>
            </div>
          </div>
        ) : viewTask ? (
          <MarkdownViewer task={viewTask} status="success" />
        ) : null}
      </div>
    </div>
  )
}

export default DocumentDetailPage
