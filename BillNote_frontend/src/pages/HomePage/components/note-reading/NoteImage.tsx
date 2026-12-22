import { FC, useState } from 'react'
import { useInView } from 'react-intersection-observer'
import { Clock, Expand, ImageOff } from 'lucide-react'
import { cn } from '@/lib/utils'
import { parseMissingTimestamp } from './reading'

interface NoteImageProps {
  src?: string
  alt?: string
  /** 原片时间（秒），由 remark 插件或占位图地址解析得到 */
  seconds?: number | string
  label?: string
  originUrl?: string
  /** 打开灯箱；未传时点击不放大 */
  onOpen?: (src: string) => void
}

/**
 * 正文截图：
 * - 进入视口附近才真正发起请求（长文不会一次性拉全部图片）
 * - 加载中显示骨架，失败显示占位而不是破图
 * - 加载成功后右上角提示可放大，底部带原片时间戳跳转
 */
const NoteImage: FC<NoteImageProps> = ({ src = '', alt, seconds, label, originUrl, onOpen }) => {
  const { ref, inView } = useInView({ triggerOnce: true, rootMargin: '320px 0px' })
  const [state, setState] = useState<'loading' | 'loaded' | 'error'>('loading')
  const missing = parseMissingTimestamp(src)
  const ts = missing
    ? missing
    : typeof seconds === 'string' && seconds
      ? { seconds: Number(seconds), label: label || '' }
      : typeof seconds === 'number' && Number.isFinite(seconds)
        ? { seconds, label: label || '' }
        : null
  const showPlaceholder = Boolean(missing) || state === 'error'
  const caption = alt && alt !== '笔记截图' ? alt : ''

  return (
    <figure ref={ref} className="note-figure">
      <div className="note-figure-frame">
        {showPlaceholder ? (
          <div className="note-figure-fallback" role="img" aria-label={caption || '截图暂时无法加载'}>
            <ImageOff className="h-5 w-5 shrink-0" />
            <div className="min-w-0">
              <p className="text-xs font-medium">截图暂时无法加载</p>
              <p className="text-muted-foreground mt-0.5 text-[11px]">
                {missing ? '原片截图生成失败，可回看原视频对应位置' : '图片地址可能已失效，正文内容不受影响'}
              </p>
            </div>
          </div>
        ) : (
          <>
            {state === 'loading' && <div className="note-figure-skeleton" aria-hidden />}
            {inView && (
              <button
                type="button"
                className={cn('note-figure-button', state !== 'loaded' && 'pointer-events-none')}
                onClick={() => onOpen?.(src)}
                aria-label={caption ? `放大查看：${caption}` : '放大查看截图'}
              >
                <img
                  src={src}
                  alt={caption || '笔记截图'}
                  loading="lazy"
                  decoding="async"
                  referrerPolicy="no-referrer"
                  onLoad={() => setState('loaded')}
                  onError={() => setState('error')}
                  className={cn('note-figure-img', state === 'loaded' ? 'opacity-100' : 'opacity-0')}
                />
                {state === 'loaded' && (
                  <>
                    <span className="note-figure-hint">
                      <Expand className="h-3 w-3" />
                      点击放大
                    </span>
                    <span className="note-figure-overlay" aria-hidden />
                  </>
                )}
              </button>
            )}
          </>
        )}
      </div>
      {(caption || ts) && (
        <figcaption className="note-figcaption">
          {ts && originUrl ? (
            <a href={originUrl} target="_blank" rel="noopener noreferrer" className="note-time-chip">
              <Clock className="h-3 w-3" />
              原片 {ts.label}
            </a>
          ) : (
            ts && (
              <span className="note-time-chip">
                <Clock className="h-3 w-3" />
                {ts.label}
              </span>
            )
          )}
          {caption && <span className="min-w-0 truncate">{caption}</span>}
        </figcaption>
      )}
    </figure>
  )
}

export default NoteImage
