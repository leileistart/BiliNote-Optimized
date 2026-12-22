import { FC, useCallback, useEffect } from 'react'
import { ChevronLeft, ChevronRight, Clock, X } from 'lucide-react'
import { cn } from '@/lib/utils'
import type { NoteImageItem } from './reading'

interface NoteLightboxProps {
  items: NoteImageItem[]
  index: number
  onIndexChange: (index: number) => void
  onClose: () => void
}

/** 截图灯箱：支持 Esc 关闭、左右方向键翻页、点击遮罩关闭。 */
const NoteLightbox: FC<NoteLightboxProps> = ({ items, index, onIndexChange, onClose }) => {
  const open = index >= 0 && index < items.length
  const current = open ? items[index] : null
  const hasPrev = index > 0
  const hasNext = index < items.length - 1

  const go = useCallback(
    (step: number) => {
      const next = index + step
      if (next >= 0 && next < items.length) onIndexChange(next)
    },
    [index, items.length, onIndexChange],
  )

  useEffect(() => {
    if (!open) return
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault()
        onClose()
      } else if (event.key === 'ArrowLeft') {
        event.preventDefault()
        go(-1)
      } else if (event.key === 'ArrowRight') {
        event.preventDefault()
        go(1)
      }
    }
    window.addEventListener('keydown', onKeyDown)
    const previousOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => {
      window.removeEventListener('keydown', onKeyDown)
      document.body.style.overflow = previousOverflow
    }
  }, [open, go, onClose])

  if (!open || !current) return null

  return (
    <div
      className="note-lightbox"
      role="dialog"
      aria-modal="true"
      aria-label="截图预览"
      onClick={onClose}
    >
      <div className="note-lightbox-bar" onClick={event => event.stopPropagation()}>
        <span className="text-muted-foreground text-xs tabular-nums">
          {items.length > 1 ? `${index + 1} / ${items.length}` : '截图预览'}
        </span>
        <button type="button" className="note-lightbox-icon" onClick={onClose} aria-label="关闭预览">
          <X className="h-4 w-4" />
        </button>
      </div>

      <div className="note-lightbox-stage" onClick={event => event.stopPropagation()}>
        {hasPrev && (
          <button
            type="button"
            className={cn('note-lightbox-nav', 'left-2 sm:left-4')}
            onClick={() => go(-1)}
            aria-label="上一张"
          >
            <ChevronLeft className="h-5 w-5" />
          </button>
        )}
        <img src={current.src} alt={current.alt} className="note-lightbox-img" />
        {hasNext && (
          <button
            type="button"
            className={cn('note-lightbox-nav', 'right-2 sm:right-4')}
            onClick={() => go(1)}
            aria-label="下一张"
          >
            <ChevronRight className="h-5 w-5" />
          </button>
        )}
      </div>

      <div className="note-lightbox-foot" onClick={event => event.stopPropagation()}>
        {current.originUrl && current.label && (
          <a
            href={current.originUrl}
            target="_blank"
            rel="noopener noreferrer"
            className="note-time-chip"
          >
            <Clock className="h-3.5 w-3.5" />
            跳到原片 {current.label}
          </a>
        )}
        <p className="text-muted-foreground max-w-[70vw] truncate text-xs">{current.alt}</p>
      </div>
    </div>
  )
}

export default NoteLightbox
