import { FC, useCallback, useEffect, useState } from 'react'
import ReactMarkdown from 'react-markdown'
import gfm from 'remark-gfm'
import toast from 'react-hot-toast'
import { formatDateTime } from '@/lib/workspace'
import { listVersions, getVersion, activateVersion } from '@/services/versions'
import type { DocumentVersionItem, DocumentVersionDetail } from '@/services/versions'

/**
 * FR-29：版本历史抽屉。
 *
 * 左右对照（当前正文 ↔ 所选版本）+ 一键回滚。
 * 回滚不删任何旧版：旧内容写为当前 + 新增一个 rollback 版本。
 */

const SOURCE_LABELS: Record<string, string> = {
  generate: '首次生成',
  regenerate: '重新生成',
  rollback: '回滚恢复',
  edit: '手动编辑',
}

const sourceLabel = (meta?: Record<string, any>) => {
  const source = String(meta?.source || 'generate')
  return SOURCE_LABELS[source] || source
}

interface Props {
  documentId: string
  currentContent: string
  onClose: () => void
  onRestored: () => void
}

const VersionHistorySheet: FC<Props> = ({ documentId, currentContent, onClose, onRestored }) => {
  const [versions, setVersions] = useState<DocumentVersionItem[]>([])
  const [loading, setLoading] = useState(true)
  const [viewing, setViewing] = useState<DocumentVersionDetail | null>(null)
  const [busyNo, setBusyNo] = useState<number | null>(null)

  const load = useCallback(async () => {
    setLoading(true)
    try {
      setVersions(await listVersions(documentId))
    } catch (err: any) {
      toast.error(err?.msg || '版本列表加载失败')
    } finally {
      setLoading(false)
    }
  }, [documentId])

  useEffect(() => {
    load()
  }, [load])

  const handleView = async (versionNo: number) => {
    if (viewing?.version_no === versionNo) {
      setViewing(null)
      return
    }
    try {
      setViewing(await getVersion(documentId, versionNo))
    } catch (err: any) {
      toast.error(err?.msg || '版本内容加载失败')
    }
  }

  const handleRestore = async (versionNo: number) => {
    if (!window.confirm(`确定回滚到 v${versionNo} 吗？当前正文会被旧版覆盖（旧版本仍保留）。`)) return
    setBusyNo(versionNo)
    try {
      const result = await activateVersion(documentId, versionNo)
      toast.success(`已回滚到 v${versionNo}（存为 v${result.version_no}）`)
      setViewing(null)
      await load()
      onRestored()
    } catch (err: any) {
      toast.error(err?.msg || '回滚失败')
    } finally {
      setBusyNo(null)
    }
  }

  return (
    <div className="sheet">
      <div className="scrim" onClick={onClose} />
      <div className="panel">
        <div className="panel-head">
          <div>
            <h2 className="pb-title-m">版本历史</h2>
            <p className="pb-caption">
              每次生成/回滚都留底 · 最多保留 10 版 · 回滚不删旧版。
            </p>
          </div>
          <button type="button" className="pb-btn pb-btn-quiet pb-btn-sm" onClick={onClose}>
            关闭
          </button>
        </div>

        {loading && <p className="pb-caption" style={{ padding: '12px 4px' }}>正在加载版本…</p>}
        {!loading && versions.length === 0 && (
          <p className="pb-caption" style={{ padding: '12px 4px' }}>
            这篇还没有版本记录（旧版本升级前生成的笔记不会自动补录）。
          </p>
        )}

        {versions.map(v => (
          <div key={v.version_no} className="ver-row">
            <span className="ver-no">v{v.version_no}</span>
            <div className="ver-info">
              <span>
                {sourceLabel(v.meta)}
                {v.meta?.model ? ` · ${v.meta.model}` : ''}
                {v.meta?.restored_from ? ` · 来自 v${v.meta.restored_from}` : ''}
              </span>
              <span className="pb-caption">{formatDateTime(v.created_at)}</span>
            </div>
            <button
              type="button"
              className="pb-btn pb-btn-quiet pb-btn-sm"
              onClick={() => handleView(v.version_no)}
            >
              {viewing?.version_no === v.version_no ? '收起' : '对照'}
            </button>
            <button
              type="button"
              className="pb-btn pb-btn-outline pb-btn-sm"
              disabled={busyNo !== null}
              onClick={() => handleRestore(v.version_no)}
            >
              {busyNo === v.version_no ? '回滚中…' : '回滚'}
            </button>
          </div>
        ))}

        {viewing && (
          <div className="ver-compare">
            <div className="ver-col">
              <div className="col-head">当前正文</div>
              <div className="ver-body">
                <ReactMarkdown remarkPlugins={[gfm]}>{currentContent || '（空）'}</ReactMarkdown>
              </div>
            </div>
            <div className="spine" />
            <div className="ver-col">
              <div className="col-head">v{viewing.version_no} · {sourceLabel(viewing.meta)}</div>
              <div className="ver-body">
                <ReactMarkdown remarkPlugins={[gfm]}>{viewing.content_md || '（空）'}</ReactMarkdown>
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}

export default VersionHistorySheet
