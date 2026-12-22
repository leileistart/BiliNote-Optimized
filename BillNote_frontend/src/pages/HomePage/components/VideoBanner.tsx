import { useState } from 'react'
import { ExternalLink, Play } from 'lucide-react'
import { formatDuration } from '@/lib/workspace'
import type { AudioMeta } from '@/store/taskStore'

interface VideoBannerProps {
  audioMeta?: AudioMeta
  videoUrl?: string
}

/** 平台 label 映射 */
const platformLabel: Record<string, string> = {
  bilibili: '哔哩哔哩',
  youtube: 'YouTube',
  douyin: '抖音',
  kuaishou: '快手',
  xiaohongshu: '小红书',
  xiaoyuzhou: '小宇宙',
}

/**
 * 来源卡片：不放整块高饱和封面，改成和正文同一套底色的信息条，
 * 长时间阅读时不会抢走注意力，同时保留封面、作者、平台、时长与回原片入口。
 */
export default function VideoBanner({ audioMeta, videoUrl }: VideoBannerProps) {
  const [coverFailed, setCoverFailed] = useState(false)
  if (!audioMeta) return null

  const rawCover = audioMeta.cover_url
  // 通过后端代理加载封面，避免跨域/Referrer 限制
  const apiBase = String(import.meta.env.VITE_API_BASE_URL || 'api').replace(/\/$/, '')
  const coverUrl = rawCover && !coverFailed
    ? `${apiBase}/image_proxy?url=${encodeURIComponent(rawCover)}`
    : ''
  const title = audioMeta.title
  const uploader = audioMeta.raw_info?.uploader || ''
  const platform = platformLabel[audioMeta.platform] || audioMeta.platform || ''
  const duration = formatDuration(audioMeta.duration)
  const originalUrl = videoUrl || audioMeta.raw_info?.webpage_url || ''

  return (
    <div className="mb-5 flex items-center gap-3 rounded-xl border border-border bg-muted/30 px-3 py-2.5">
      <div className="bg-primary-light flex h-12 w-16 shrink-0 items-center justify-center overflow-hidden rounded-md dark:bg-primary/15">
        {coverUrl ? (
          <img
            src={coverUrl}
            alt=""
            referrerPolicy="no-referrer"
            onError={() => setCoverFailed(true)}
            className="h-full w-full object-cover"
          />
        ) : (
          <Play className="text-primary h-4 w-4" />
        )}
      </div>

      <div className="min-w-0 flex-1">
        <p className="truncate text-sm font-medium" title={title}>
          {title}
        </p>
        <p className="text-muted-foreground mt-0.5 flex flex-wrap items-center gap-x-1.5 text-[11px]">
          {uploader && <span className="max-w-[40%] truncate">{uploader}</span>}
          {uploader && platform && <span className="text-muted-foreground/50">·</span>}
          {platform && <span>{platform}</span>}
          {duration && (
            <>
              <span className="text-muted-foreground/50">·</span>
              <span className="tabular-nums">{duration}</span>
            </>
          )}
        </p>
      </div>

      {originalUrl && (
        <a
          href={originalUrl}
          target="_blank"
          rel="noopener noreferrer"
          className="text-muted-foreground hover:border-primary/40 hover:text-primary inline-flex shrink-0 items-center gap-1 rounded-md border border-border px-2 py-1 text-[11px] font-medium transition-colors"
        >
          <ExternalLink className="h-3 w-3" />
          <span className="hidden sm:inline">原视频</span>
        </a>
      )}
    </div>
  )
}
