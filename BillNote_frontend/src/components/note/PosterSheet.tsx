import { FC, useEffect, useMemo, useRef, useState } from 'react'
import { toPng } from 'html-to-image'
import toast from 'react-hot-toast'
import { platformLabel } from '@/lib/workspace'
import { safeFileName } from '@/lib/utils'

/**
 * FR-28 · 长图海报（阅读页入口）。
 *
 * 纯前端渲染：离屏 DOM 卡片 → html-to-image 截为 PNG 下载。
 * 宽度 750（默认）/ 1080；主题 2 套（浅色阅读 / 深色卡片）；不做自定义配色。
 * 要点取正文一级小节标题（与后端推送退化口径一致），最多 6 条；
 * 成图超高时提示减少要点数（不硬截断文字）。
 */

type PosterTheme = 'light' | 'dark'
type PosterWidth = 750 | 1080

const MAX_HEIGHT = 4096
const MAX_POINTS = 6

/** 取正文一级小节标题作为要点（最多 MAX_POINTS 条） */
const extractPoints = (markdown: string): string[] => {
  const points: string[] = []
  for (const line of (markdown || '').split('\n')) {
    const s = line.trim()
    if (s.startsWith('## ')) {
      const text = s.slice(3).trim()
      if (text) points.push(text)
      if (points.length >= MAX_POINTS) break
    }
  }
  return points
}

interface Props {
  title: string
  content: string
  platform: string
  videoUrl?: string
  onClose: () => void
}

const PosterSheet: FC<Props> = ({ title, content, platform, videoUrl, onClose }) => {
  const [theme, setTheme] = useState<PosterTheme>('light')
  const [width, setWidth] = useState<PosterWidth>(750)
  const [selected, setSelected] = useState<number[]>([])
  const [exporting, setExporting] = useState(false)
  const cardRef = useRef<HTMLDivElement>(null)

  const allPoints = useMemo(() => extractPoints(content), [content])

  // 默认全选（没有小节就留空，海报只出标题 + 来源）
  useEffect(() => {
    setSelected(allPoints.map((_, i) => i))
  }, [allPoints])

  const download = (dataUrl: string, filename: string) => {
    const a = document.createElement('a')
    a.href = dataUrl
    a.download = filename
    a.click()
  }

  const handleExport = async () => {
    const node = cardRef.current
    if (!node) return
    setExporting(true)
    try {
      const dataUrl = await toPng(node, {
        pixelRatio: 2,
        width,
        backgroundColor: theme === 'light' ? '#faf7f2' : '#141414',
      })
      const img = new Image()
      img.src = dataUrl
      await new Promise<void>(resolve => {
        img.onload = () => resolve()
        img.onerror = () => resolve()
      })
      if (img.height > MAX_HEIGHT) {
        toast.error(`成图高 ${Math.round(img.height)}px 超过 4096px 上限，去掉几条要点再导`, { duration: 5000 })
        return
      }
      download(dataUrl, `${safeFileName(title)}-海报.png`)
      toast.success('海报已下载')
    } catch (err: any) {
      toast.error(err?.message || '海报生成失败')
    } finally {
      setExporting(false)
    }
  }

  const dark = theme === 'dark'
  const shown = allPoints.filter((_, i) => selected.includes(i))

  return (
    <div className="sheet">
      <div className="scrim" onClick={onClose} />
      <div className="panel">
        <div className="panel-head">
          <div>
            <h2 className="pb-title-m">导出长图海报</h2>
            <p className="pb-caption">选主题与宽度 → 预览 → 下载 PNG。要点来自正文的小节标题。</p>
          </div>
          <button type="button" className="pb-btn pb-btn-quiet pb-btn-sm" onClick={onClose}>
            关闭
          </button>
        </div>

        <div className="poster-opts">
          <div className="pb-seg" role="group" aria-label="海报主题">
            <button type="button" aria-pressed={theme === 'light'} onClick={() => setTheme('light')}>
              浅色阅读
            </button>
            <button type="button" aria-pressed={theme === 'dark'} onClick={() => setTheme('dark')}>
              深色卡片
            </button>
          </div>
          <div className="pb-seg" role="group" aria-label="海报宽度">
            <button type="button" aria-pressed={width === 750} onClick={() => setWidth(750)}>
              750px
            </button>
            <button type="button" aria-pressed={width === 1080} onClick={() => setWidth(1080)}>
              1080px
            </button>
          </div>
          <button
            type="button"
            className="pb-btn pb-btn-solid pb-btn-sm"
            disabled={exporting}
            onClick={handleExport}
          >
            {exporting ? '生成中…' : '下载 PNG'}
          </button>
        </div>

        {allPoints.length > 0 && (
          <div className="poster-points">
            {allPoints.map((p, i) => (
              <label key={i} className="chk-inline">
                <input
                  type="checkbox"
                  checked={selected.includes(i)}
                  onChange={e =>
                    setSelected(
                      e.target.checked ? [...selected, i] : selected.filter(x => x !== i),
                    )
                  }
                />
                {p}
              </label>
            ))}
          </div>
        )}

        {/* 海报预览：卡片按真实尺寸渲染，外层 zoom 等比缩放（zoom 不在卡片上，导出不受影响） */}
        <div className="poster-preview">
          <div style={{ zoom: width === 750 ? 0.45 : 0.34 } as React.CSSProperties}>
            <div
              ref={cardRef}
            className="poster-card"
            style={{
              width,
              background: dark ? '#141414' : '#faf7f2',
              color: dark ? '#f2ede4' : '#26221c',
              padding: width === 750 ? 44 : 56,
              boxSizing: 'border-box',
              fontFamily: "'PingFang SC', 'Microsoft YaHei', 'Noto Sans SC', sans-serif",
              display: 'flex',
              flexDirection: 'column',
              gap: width === 750 ? 18 : 22,
            }}
          >
            <div
              style={{
                fontSize: width === 750 ? 13 : 15,
                color: dark ? '#9a938a' : '#8a8378',
                letterSpacing: 2,
              }}
            >
              书童整理 · {platformLabel(platform)}
            </div>
            <div
              style={{
                fontSize: width === 750 ? 30 : 38,
                fontWeight: 700,
                lineHeight: 1.35,
                color: dark ? '#f2ede4' : '#26221c',
                overflowWrap: 'anywhere',
              }}
            >
              {title}
            </div>
            <div
              style={{
                width: 44,
                height: 3,
                background: dark ? '#b3542e' : '#a4472a',
              }}
            />
            {shown.map((p, i) => (
              <div
                key={i}
                style={{
                  display: 'flex',
                  gap: 12,
                  alignItems: 'baseline',
                  fontSize: width === 750 ? 16 : 19,
                  lineHeight: 1.7,
                }}
              >
                <span style={{ color: dark ? '#b3542e' : '#a4472a', fontWeight: 700, flexShrink: 0 }}>
                  {String(i + 1).padStart(2, '0')}
                </span>
                <span>{p}</span>
              </div>
            ))}
            {shown.length === 0 && (
              <div style={{ fontSize: width === 750 ? 16 : 19, color: dark ? '#9a938a' : '#8a8378' }}>
                （未选要点，只出标题）
              </div>
            )}
            <div
              style={{
                marginTop: width === 750 ? 14 : 20,
                paddingTop: width === 750 ? 14 : 18,
                borderTop: `1px solid ${dark ? '#2c2c2c' : '#e2dbd0'}`,
                display: 'flex',
                justifyContent: 'space-between',
                gap: 16,
                fontSize: width === 750 ? 12 : 14,
                color: dark ? '#9a938a' : '#8a8378',
              }}
            >
              <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                {videoUrl || '书童 Pageboy 生成'}
              </span>
              <span style={{ flexShrink: 0 }}>书童 Pageboy 生成</span>
            </div>
          </div>
          </div>
        </div>
      </div>
    </div>
  )
}
export default PosterSheet
