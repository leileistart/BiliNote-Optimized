import { FC, useEffect, useMemo, useState } from 'react'
import { platformLabel } from '@/lib/workspace'

/**
 * 书童 · 卡片封面（生成页「最近整理完的」与笔记库共用）。
 *
 * 两态：
 * 1. 有平台封面且加载成功 → 16:10 封面图 + 平台角标 + 时长角标（referrerPolicy=no-referrer 防 B 站防盗链，夜读降亮度）。
 * 2. 无封面或图片加载失败 → 文字书封（纸墨色调，简洁标题 ≤20 字，零额外模型调用）。
 */

const TONES = ['tone-a', 'tone-b', 'tone-c', 'tone-d', 'tone-e', 'tone-f'] as const

const toneForId = (id: string) => {
  let h = 0
  for (let i = 0; i < id.length; i += 1) h = (h * 31 + id.charCodeAt(i)) >>> 0
  return TONES[h % TONES.length]
}

/** 去掉「【课程21讲】」类前缀标签，超长原标题按语义边界截到 20 字内 */
export const shortCoverTitle = (title?: string) => {
  const raw = (title || '').trim()
  if (!raw) return '未命名笔记'
  const stripped = raw.replace(/^[【\[「].*?[】\]」]\s*/g, '').trim() || raw
  if (stripped.length <= 20) return stripped
  const slice = stripped.slice(0, 19).replace(/[—－\-｜|\s]+$/g, "")
  const cut = slice.match(/^(.*[，。、：；！？·—｜|\s])(?=.{2,})/)
  const base = cut && cut[1].length >= 10 ? cut[1].replace(/[，、：；—－\-｜|\s]+$/g, '') : slice
  return `${base}…`
}

export const formatCardDuration = (sec?: number | null) => {
  if (!sec || !Number.isFinite(sec) || sec <= 0) return null
  const m = Math.floor(sec / 60)
  const s = Math.floor(sec % 60)
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`
}

/** 卡片元信息：优先「时长 → 字数」；字数缺失或为 0 时不硬写「0 字」，退为时长或日期 */
export const cardStatText = (doc: {
  duration?: number
  charCount?: number
  content?: string
  createdAt?: string
  dateText?: string
}) => {
  const dur = formatCardDuration(doc.duration)
  const chars =
    doc.charCount ?? (doc.content ? doc.content.replace(/\s/g, '').length : 0)
  if (dur && chars > 0) return `${dur} → ${chars.toLocaleString('en-US')} 字`
  if (chars > 0) return `${chars.toLocaleString('en-US')} 字`
  if (dur) return dur
  return doc.dateText || ''
}

interface NoteCoverProps {
  id: string
  title: string
  platform?: string
  duration?: number
  coverUrl?: string
}

const NoteCover: FC<NoteCoverProps> = ({ id, title, platform, duration, coverUrl }) => {
  const [imgFailed, setImgFailed] = useState(false)
  useEffect(() => setImgFailed(false), [coverUrl])

  const dur = formatCardDuration(duration)
  const tone = useMemo(() => toneForId(id || title), [id, title])
  const pf = platformLabel(platform)
  const showImage = Boolean(coverUrl) && !imgFailed

  if (showImage) {
    return (
      <div className="thumb ncv">
        <img
          src={coverUrl}
          alt=""
          loading="lazy"
          referrerPolicy="no-referrer"
          onError={() => setImgFailed(true)}
        />
        <span className="pf">{pf}</span>
        {dur && <span className="dur">{dur}</span>}
      </div>
    )
  }

  return (
    <div className="thumb ncv">
      <div className={`bookcover ${tone}`}>
        <span className="bc-tag">{pf} · 书封</span>
        <div className="bc-title">{shortCoverTitle(title)}</div>
        <div className="bc-foot">
          <span>书童笔记</span>
          {dur && <span>{dur}</span>}
        </div>
      </div>
    </div>
  )
}

export default NoteCover
