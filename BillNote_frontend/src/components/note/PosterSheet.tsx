import { FC, useEffect, useMemo, useRef, useState } from 'react'
import { toPng } from 'html-to-image'
import toast from 'react-hot-toast'
import { platformLabel } from '@/lib/workspace'
import { safeFileName } from '@/lib/utils'
import {
  POSTER_MAX_POINTS,
  extractPosterContent,
  type PosterContent,
} from '@/lib/posterContent'
import { exportPosterPng, type SavedExport } from '@/lib/exporting'

/**
 * FR-28 · 长图海报（阅读页入口）。
 *
 * 2027-01 重构（产品评审后）：不再把 `##` 标题平铺成「目录卡」，而是四段式传达结构：
 *   ① 价值主张（一句话导语，可编辑）→ ② 编号主线 / 要点（每条 = 干净标题 + 一句要点，可编辑）
 *   → ③ 流程步骤 / 核心要点两套模板（按正文自动判别，可手动切换）→ ④ 干净来源（去追踪参数 + 搜索词 + 日期）
 * 导出改走系统保存对话框（桌面端），保存后显示完整路径；Web 端退回浏览器下载并明确告知。
 */

type PosterTheme = 'light' | 'dark'
type PosterWidth = 750 | 1080
type PosterTemplate = 'flow' | 'keypoints'

const MAX_HEIGHT = 4096

interface EditablePoint {
  id: string
  heading: string
  text: string
  checked: boolean
}

interface Props {
  title: string
  content: string
  platform: string
  videoUrl?: string
  createdAt?: string
  onClose: () => void
  /** 导出成功（桌面端含完整保存路径）时回调，父级可弹「已保存」结果框 */
  onExported?: (saved: SavedExport) => void
}

const PosterSheet: FC<Props> = ({ title, content, platform, videoUrl, createdAt, onClose, onExported }) => {
  const [theme, setTheme] = useState<PosterTheme>('light')
  const [width, setWidth] = useState<PosterWidth>(750)
  const [exporting, setExporting] = useState(false)
  const [template, setTemplate] = useState<PosterTemplate>('flow')
  const [summary, setSummary] = useState('')
  const [points, setPoints] = useState<EditablePoint[]>([])
  const cardRef = useRef<HTMLDivElement>(null)

  const extracted: PosterContent = useMemo(
    () => extractPosterContent(content, { title, platform, videoUrl, createdAt }),
    [content, title, platform, videoUrl, createdAt],
  )

  // 内容变化 / 首次进入：用自动提取结果初始化（同时作为「恢复自动提取」的复位点）
  const applyAuto = (src: PosterContent) => {
    setSummary(src.summary)
    setTemplate(src.template)
    setPoints(src.points.map(p => ({ id: p.id, heading: p.heading, text: p.text, checked: true })))
  }
  useEffect(() => {
    applyAuto(extracted)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [extracted])

  const updatePoint = (id: string, patch: Partial<EditablePoint>) => {
    setPoints(prev => prev.map(p => (p.id === id ? { ...p, ...patch } : p)))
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
        toast.error(`成图高 ${Math.round(img.height)}px 超过 ${MAX_HEIGHT}px 上限，少勾几条要点或缩短要点文字再导`, {
          duration: 5000,
        })
        return
      }
      const saved = await exportPosterPng(`${safeFileName(title)}-海报`, dataUrl)
      if (!saved) return // 用户取消保存对话框
      if (saved.viaBrowser) {
        toast.success(`海报已交给浏览器下载：${saved.file_name}（默认在系统下载目录）`)
      } else {
        toast.success(`海报已保存：${saved.file_path}`)
      }
      onExported?.(saved)
    } catch (err: any) {
      toast.error(err?.msg || err?.message || '海报生成失败')
    } finally {
      setExporting(false)
    }
  }

  const dark = theme === 'dark'
  const fg = dark ? '#f2ede4' : '#26221c'
  const fg2 = dark ? '#c7bfb2' : '#5c554a'
  const muted = dark ? '#9a938a' : '#8a8378'
  const accent = dark ? '#c9633a' : '#a4472a'
  const line = dark ? '#2c2c2c' : '#e2dbd0'
  const shown = points.filter(p => p.checked)
  const truncated = extracted.totalSections > POSTER_MAX_POINTS

  const footerSearch = `搜索：${title}`

  return (
    <div className="sheet">
      <div className="scrim" onClick={onClose} />
      <div className="panel">
        <div className="panel-head">
          <div>
            <h2 className="pb-title-m">导出长图海报</h2>
            <p className="pb-caption">
              价值主张 + 主线要点 + 干净来源。内容自动从正文提取，可逐条改写；选主题与宽度后保存 PNG。
            </p>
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
          <div className="pb-seg" role="group" aria-label="海报模板">
            <button type="button" aria-pressed={template === 'flow'} onClick={() => setTemplate('flow')}>
              流程步骤
            </button>
            <button type="button" aria-pressed={template === 'keypoints'} onClick={() => setTemplate('keypoints')}>
              核心要点
            </button>
          </div>
          <button
            type="button"
            className="pb-btn pb-btn-solid pb-btn-sm"
            disabled={exporting}
            onClick={handleExport}
          >
            {exporting ? '生成中…' : '保存 PNG'}
          </button>
        </div>

        {/* 可编辑内容区 */}
        <div className="poster-editor">
          <div className="field">
            <label htmlFor="poster-summary">价值主张（一句话导语，留空则不显示）</label>
            <textarea
              id="poster-summary"
              rows={2}
              value={summary}
              maxLength={120}
              placeholder="这篇笔记想解决什么问题 / 读完得到什么"
              onChange={e => setSummary(e.target.value)}
            />
          </div>

          <div className="poster-edit-head">
            <span className="sub-head" style={{ margin: '14px 0 6px' }}>
              要点（{shown.length}/{points.length} 已选，可改写）
            </span>
            <button
              type="button"
              className="pb-btn pb-btn-quiet pb-btn-sm"
              onClick={() => applyAuto(extracted)}
              title="丢弃手动改写，重新按正文自动提取"
            >
              恢复自动提取
            </button>
          </div>
          {truncated && (
            <p className="pb-caption" style={{ margin: '0 0 6px' }}>
              正文共 {extracted.totalSections} 节，海报只取前 {POSTER_MAX_POINTS} 节；其余小节可手动补进下面的要点。
            </p>
          )}
          {points.length === 0 ? (
            <p className="pb-caption">正文没有二级标题（##），海报将只显示标题与来源。可在下方预览里确认。</p>
          ) : (
            <div className="poster-points">
              {points.map(p => (
                <div className="poster-edit-row" key={p.id}>
                  <input
                    type="checkbox"
                    checked={p.checked}
                    aria-label={`显示要点：${p.heading}`}
                    onChange={e => updatePoint(p.id, { checked: e.target.checked })}
                  />
                  <div className="poster-edit-fields">
                    <input
                      className="poster-edit-heading"
                      value={p.heading}
                      maxLength={40}
                      onChange={e => updatePoint(p.id, { heading: e.target.value })}
                      placeholder="要点标题"
                    />
                    <input
                      className="poster-edit-text"
                      value={p.text}
                      maxLength={80}
                      onChange={e => updatePoint(p.id, { text: e.target.value })}
                      placeholder="一句话要点（可留空）"
                    />
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>

        {/* 海报预览：卡片按真实尺寸渲染，外层 zoom 等比缩放（zoom 不在卡片上，导出不受影响） */}
        <div className="poster-preview">
          <div style={{ zoom: width === 750 ? 0.45 : 0.34 } as React.CSSProperties}>
            <div
              ref={cardRef}
              className="poster-card"
              style={{
                width,
                background: dark ? '#141414' : '#faf7f2',
                color: fg,
                padding: width === 750 ? 44 : 56,
                boxSizing: 'border-box',
                fontFamily: "'PingFang SC', 'Microsoft YaHei', 'Noto Sans SC', sans-serif",
                display: 'flex',
                flexDirection: 'column',
                gap: width === 750 ? 18 : 22,
              }}
            >
              {/* 眉题：来源平台 + 日期 */}
              <div
                style={{
                  display: 'flex',
                  justifyContent: 'space-between',
                  gap: 16,
                  fontSize: width === 750 ? 13 : 15,
                  color: muted,
                  letterSpacing: 1.5,
                }}
              >
                <span>书童整理 · {platformLabel(platform)}</span>
                {extracted.dateLabel && <span>{extracted.dateLabel}</span>}
              </div>

              {/* 标题 */}
              <div
                style={{
                  fontSize: width === 750 ? 30 : 38,
                  fontWeight: 700,
                  lineHeight: 1.35,
                  color: fg,
                  overflowWrap: 'anywhere',
                }}
              >
                {title}
              </div>

              {/* 价值主张 */}
              {summary.trim() && (
                <div
                  style={{
                    fontSize: width === 750 ? 16 : 19,
                    lineHeight: 1.7,
                    color: fg2,
                    overflowWrap: 'anywhere',
                  }}
                >
                  {summary.trim()}
                </div>
              )}

              <div style={{ width: 44, height: 3, background: accent, flexShrink: 0 }} />

              {/* 主线：流程步骤 or 核心要点 */}
              {template === 'flow' ? (
                <div style={{ display: 'flex', flexDirection: 'column', gap: width === 750 ? 16 : 20 }}>
                  {shown.map((p, i) => (
                    <div key={p.id} style={{ display: 'flex', gap: 14, alignItems: 'flex-start' }}>
                      <div
                        style={{
                          width: width === 750 ? 32 : 38,
                          height: width === 750 ? 32 : 38,
                          borderRadius: 999,
                          background: accent,
                          color: '#faf7f2',
                          fontWeight: 700,
                          fontSize: width === 750 ? 15 : 17,
                          display: 'flex',
                          alignItems: 'center',
                          justifyContent: 'center',
                          flexShrink: 0,
                          marginTop: 2,
                        }}
                      >
                        {i + 1}
                      </div>
                      <div style={{ minWidth: 0 }}>
                        <div
                          style={{
                            fontSize: width === 750 ? 18 : 21,
                            fontWeight: 700,
                            lineHeight: 1.45,
                            color: fg,
                            overflowWrap: 'anywhere',
                          }}
                        >
                          {p.heading || '（未命名要点）'}
                        </div>
                        {p.text.trim() && (
                          <div
                            style={{
                              marginTop: 4,
                              fontSize: width === 750 ? 14 : 16,
                              lineHeight: 1.65,
                              color: fg2,
                              overflowWrap: 'anywhere',
                            }}
                          >
                            {p.text.trim()}
                          </div>
                        )}
                      </div>
                    </div>
                  ))}
                </div>
              ) : (
                <div style={{ display: 'flex', flexDirection: 'column', gap: width === 750 ? 14 : 18 }}>
                  {shown.map(p => (
                    <div key={p.id} style={{ display: 'flex', gap: 12, alignItems: 'flex-start' }}>
                      <span
                        style={{
                          width: 7,
                          height: 7,
                          marginTop: width === 750 ? 9 : 11,
                          background: accent,
                          flexShrink: 0,
                        }}
                      />
                      <div style={{ minWidth: 0 }}>
                        <div
                          style={{
                            fontSize: width === 750 ? 17 : 20,
                            fontWeight: 700,
                            lineHeight: 1.5,
                            color: fg,
                            overflowWrap: 'anywhere',
                          }}
                        >
                          {p.heading || '（未命名要点）'}
                        </div>
                        {p.text.trim() && (
                          <div
                            style={{
                              marginTop: 3,
                              fontSize: width === 750 ? 14 : 16,
                              lineHeight: 1.65,
                              color: fg2,
                              overflowWrap: 'anywhere',
                            }}
                          >
                            {p.text.trim()}
                          </div>
                        )}
                      </div>
                    </div>
                  ))}
                </div>
              )}

              {shown.length === 0 && (
                <div style={{ fontSize: width === 750 ? 16 : 19, color: muted }}>
                  （未选要点，只出标题与来源）
                </div>
              )}

              {/* 来源区：干净链接 / BV 号 + 搜索词 + 日期 + 署名 */}
              <div
                style={{
                  marginTop: width === 750 ? 12 : 18,
                  paddingTop: width === 750 ? 14 : 18,
                  borderTop: `1px solid ${line}`,
                  display: 'flex',
                  flexDirection: 'column',
                  gap: 6,
                  fontSize: width === 750 ? 12.5 : 14,
                  lineHeight: 1.5,
                  color: muted,
                }}
              >
                <div style={{ display: 'flex', justifyContent: 'space-between', gap: 16 }}>
                  <span style={{ flexShrink: 0 }}>
                    来源：{platformLabel(platform)}
                    {extracted.videoId ? ` · ${extracted.videoId}` : ''}
                  </span>
                  <span style={{ flexShrink: 0 }}>书童 Pageboy 整理</span>
                </div>
                <div style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                  {footerSearch}
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
export default PosterSheet
