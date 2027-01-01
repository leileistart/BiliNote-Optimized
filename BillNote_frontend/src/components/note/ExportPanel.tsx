import { FC, useState } from 'react'
import toast from 'react-hot-toast'
import { safeFileName } from '@/lib/utils'
import {
  exportMarkdownFile,
  exportWordFile,
  type SavedExport,
} from '@/lib/exporting'

/**
 * 统一导出面板：工具栏「导出」打开，格式可选（Markdown 笔记 / 原文 / Word / 海报）。
 * 桌面端每一步都先弹系统保存对话框选位置；导出完成后交给父级弹「已保存」结果框显示完整路径。
 */

export type ExportFormat = 'md' | 'src' | 'docx' | 'poster'

export interface ExportDoneInfo {
  format: ExportFormat
  formatLabel: string
  saved: SavedExport
  /** Word 导出时缺失的截图数（>0 时提示） */
  missingScreenshots?: number
}

interface Props {
  documentId: string
  title: string
  /** 笔记正文 markdown（已做页面级预处理） */
  noteMarkdown: string
  /** 书面原文 markdown；无原文为空串 */
  sourceMarkdown?: string
  onClose: () => void
  onOpenPoster: () => void
  onDone: (info: ExportDoneInfo) => void
}

const FORMAT_META: Record<ExportFormat, { label: string; desc: string }> = {
  md: { label: 'Markdown 笔记', desc: '整理后的正文，.md 可导入 Obsidian / Notion' },
  src: { label: 'Markdown 原文', desc: '逐字书面稿，保留口语与时间戳' },
  docx: { label: 'Word 文档', desc: '含标题层级、来源信息与截图，.docx' },
  poster: { label: '长图海报', desc: '打开海报预览（价值主张/要点/主题），导出 PNG' },
}

const ExportPanel: FC<Props> = ({
  documentId,
  title,
  noteMarkdown,
  sourceMarkdown,
  onClose,
  onOpenPoster,
  onDone,
}) => {
  const [format, setFormat] = useState<ExportFormat>('md')
  const [exporting, setExporting] = useState(false)
  const hasSource = Boolean(sourceMarkdown && sourceMarkdown.trim())

  const runExport = async () => {
    if (format === 'poster') {
      onClose()
      onOpenPoster()
      return
    }
    setExporting(true)
    try {
      const base = safeFileName(title || '笔记')
      if (format === 'md' || format === 'src') {
        const content = format === 'md' ? noteMarkdown : sourceMarkdown || ''
        if (!content.trim()) {
          toast.error(format === 'src' ? '这篇还没有原文' : '正文为空，没有可导出的内容')
          return
        }
        const name = format === 'md' ? `${base}-笔记` : `${base}-原文`
        const saved = await exportMarkdownFile(name, content)
        if (!saved) return // 取消保存对话框
        onDone({ format, formatLabel: FORMAT_META[format].label, saved })
        onClose()
      } else {
        const res = await exportWordFile(documentId, base)
        if (!res) return // 取消保存对话框
        onDone({
          format: 'docx',
          formatLabel: FORMAT_META.docx.label,
          saved: res.saved,
          missingScreenshots: res.missingScreenshots.length,
        })
        onClose()
      }
    } catch (err: any) {
      toast.error(err?.msg || err?.message || '导出失败')
    } finally {
      setExporting(false)
    }
  }

  return (
    <div
      className="pb-modal-scrim"
      role="dialog"
      aria-modal="true"
      aria-label="导出笔记"
      onClick={onClose}
    >
      <div className="pb-modal" onClick={e => e.stopPropagation()}>
        <div className="pb-modal-head">
          <h2>导出</h2>
          <button type="button" className="pb-btn pb-btn-quiet pb-btn-sm" onClick={onClose}>
            取消
          </button>
        </div>
        <div className="pb-modal-body">
          <div className="field" style={{ marginTop: 0 }}>
            <label>选择导出格式</label>
            <div className="choice-grid two">
              {(Object.keys(FORMAT_META) as ExportFormat[]).map(f => {
                const disabled = f === 'src' && !hasSource
                return (
                  <button
                    key={f}
                    type="button"
                    className="choice"
                    aria-pressed={format === f}
                    disabled={disabled}
                    onClick={() => !disabled && setFormat(f)}
                    style={disabled ? { opacity: 0.45, cursor: 'not-allowed' } : undefined}
                  >
                    <div className="k">{FORMAT_META[f].label}</div>
                    <div className="d">{disabled ? '这篇没有书面原文' : FORMAT_META[f].desc}</div>
                  </button>
                )
              })}
            </div>
          </div>
          <p className="pb-caption" style={{ marginTop: 12 }}>
            {format === 'poster'
              ? '点「导出」进入海报预览：可选模板 / 主题 / 宽度，并逐条改写要点。'
              : '点「导出」后会弹出保存对话框，由你选择保存位置与文件名；保存完成会显示完整路径。'}
          </p>
        </div>
        <div className="pb-modal-foot">
          <button type="button" className="pb-btn pb-btn-quiet pb-btn-sm" onClick={onClose}>
            取消
          </button>
          <button
            type="button"
            className="pb-btn pb-btn-solid pb-btn-sm"
            disabled={exporting}
            onClick={runExport}
          >
            {exporting ? '导出中…' : format === 'poster' ? '导出（打开海报）' : '导出…'}
          </button>
        </div>
      </div>
    </div>
  )
}

export default ExportPanel
