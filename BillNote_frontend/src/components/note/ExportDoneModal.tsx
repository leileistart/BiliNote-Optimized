import { FC, useState } from 'react'
import toast from 'react-hot-toast'
import { isDesktop } from '@/services/desktop'
import { openExportedFile, revealExportedFile } from '@/lib/exporting'
import type { ExportDoneInfo } from './ExportPanel'

/**
 * 导出完成结果框：明确告诉用户「存到哪了」，并给「打开文件 / 打开所在文件夹」两个动作。
 * （修 2027-01 实机问题：导出成功只弹一句"已下载"，用户找不到落盘位置。）
 */

interface Props {
  info: ExportDoneInfo
  onClose: () => void
}

const ExportDoneModal: FC<Props> = ({ info, onClose }) => {
  const { saved } = info
  const [busy, setBusy] = useState<'file' | 'folder' | null>(null)
  // 桌面端且拿到真实绝对路径（非浏览器下载）才有系统动作
  const canOpen = isDesktop && !saved.viaBrowser
  // 真正的「浏览器下载」只发生在 Web 端的 md/src/poster；Web 端 Word 是后端落盘并返回服务器路径
  const isBrowserDownload = !isDesktop && saved.viaBrowser && info.format !== 'docx'
  const leadText = isBrowserDownload
    ? `${info.formatLabel}：已交给浏览器下载，默认落在系统「下载」目录。`
    : `${info.formatLabel} 已保存到：`

  const handleOpen = async (kind: 'file' | 'folder') => {
    setBusy(kind)
    try {
      if (kind === 'file') await openExportedFile(saved.file_path)
      else await revealExportedFile(saved.file_path)
    } catch (err: any) {
      // Tauri invoke 的 reject 是字符串，不是 Error
      const msg = typeof err === 'string' ? err : err?.message || err?.msg || '打开失败'
      toast.error(msg)
    } finally {
      setBusy(null)
    }
  }

  return (
    <div className="pb-modal-scrim" role="dialog" aria-modal="true" aria-label="导出完成" onClick={onClose}>
      <div className="pb-modal" onClick={e => e.stopPropagation()}>
        <div className="pb-modal-head">
          <h2>导出完成</h2>
          <button type="button" className="pb-btn pb-btn-quiet pb-btn-sm" onClick={onClose}>
            关闭
          </button>
        </div>
        <div className="pb-modal-body">
          <p className="pb-caption" style={{ marginTop: 0 }}>
            {leadText}
          </p>
          <div className="export-path" role="note" aria-label="保存位置">
            {isBrowserDownload ? saved.file_name : saved.file_path}
          </div>
          {info.missingScreenshots ? (
            <p className="pb-caption" style={{ color: 'var(--pb-warn)' }}>
              有 {info.missingScreenshots} 张截图原文件已不在本机，Word 里用文字占位注明。
            </p>
          ) : null}
          {!isDesktop && info.format === 'docx' ? (
            <p className="pb-caption">文件写在后端所在机器上；本机桌面版可直接打开，网页版请到该路径取文件。</p>
          ) : null}
        </div>
        <div className="pb-modal-foot">
          {canOpen && (
            <>
              <button
                type="button"
                className="pb-btn pb-btn-outline pb-btn-sm"
                disabled={busy !== null}
                onClick={() => handleOpen('folder')}
              >
                {busy === 'folder' ? '打开中…' : '打开所在文件夹'}
              </button>
              <button
                type="button"
                className="pb-btn pb-btn-outline pb-btn-sm"
                disabled={busy !== null}
                onClick={() => handleOpen('file')}
              >
                {busy === 'file' ? '打开中…' : '打开文件'}
              </button>
            </>
          )}
          <button type="button" className="pb-btn pb-btn-solid pb-btn-sm" onClick={onClose}>
            完成
          </button>
        </div>
      </div>
    </div>
  )
}

export default ExportDoneModal
