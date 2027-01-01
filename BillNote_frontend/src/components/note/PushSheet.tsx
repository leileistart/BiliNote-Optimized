import { FC, useCallback, useEffect, useState } from 'react'
import toast from 'react-hot-toast'
import { formatDateTime } from '@/lib/workspace'
import { isDesktop, openExternalUrl } from '@/services/desktop'
import { listTargets, pushDocument, listPushRecords } from '@/services/push'
import type { PushRecordItem, PushTarget } from '@/services/push'

/**
 * FR-30：推送抽屉（阅读页入口）。
 *
 * 列出已配置的推送目标 → 一键推送本篇笔记；推送目标在 设置 → 推送与集成 里维护。
 */

const TYPE_LABELS: Record<string, string> = {
  feishu: '飞书云文档',
  feishu_bot: '飞书群消息',
  notion: 'Notion',
  flomo: 'Flomo',
}

interface Props {
  documentId: string
  documentTitle: string
  onClose: () => void
}

const PushSheet: FC<Props> = ({ documentId, documentTitle, onClose }) => {
  const [targets, setTargets] = useState<PushTarget[]>([])
  const [records, setRecords] = useState<PushRecordItem[]>([])
  const [loading, setLoading] = useState(true)
  const [busyId, setBusyId] = useState<number | null>(null)
  const [lastLink, setLastLink] = useState<{ url: string; type: string } | null>(null)

  const load = useCallback(async () => {
    setLoading(true)
    try {
      const [t, r] = await Promise.all([listTargets(), listPushRecords(documentId)])
      setTargets(t)
      setRecords(r)
    } catch (err: any) {
      toast.error(err?.msg || '推送目标加载失败')
    } finally {
      setLoading(false)
    }
  }, [documentId])

  useEffect(() => {
    load()
  }, [load])

  const handlePush = async (target: PushTarget) => {
    setBusyId(target.id)
    try {
      const result = await pushDocument(documentId, target.id)
      if (result.warning) {
        toast(result.warning, { icon: '⚠️', duration: 6000 })
      } else if (target.type === 'feishu_bot') {
        toast.success('已发到飞书群')
      } else {
        toast.success(`已推送到 ${TYPE_LABELS[target.type] || target.name}`)
      }
      if (result.external_url) setLastLink({ url: result.external_url, type: target.type })
      setRecords(await listPushRecords(documentId))
    } catch (err: any) {
      const stage = err?.failure?.stage
      const stageHint =
        stage === 'auth'
          ? '凭据可能已失效'
          : stage === 'config'
            ? '配置不完整'
            : stage === 'network'
              ? '网络不通'
              : ''
      toast.error(`${err?.msg || '推送失败'}${stageHint ? `（${stageHint}）` : ''}`)
    } finally {
      setBusyId(null)
    }
  }

  const openLink = (url: string) => {
    if (isDesktop) openExternalUrl(url).catch(() => window.open(url, '_blank', 'noopener,noreferrer'))
    else window.open(url, '_blank', 'noopener,noreferrer')
  }

  return (
    <div className="sheet">
      <div className="scrim" onClick={onClose} />
      <div className="panel">
        <div className="panel-head">
          <div>
            <h2 className="pb-title-m">推送到外部</h2>
            <p className="pb-caption">把《{documentTitle}》推到飞书 / Notion / Flomo · 目标在 设置 → 推送与集成 维护。</p>
          </div>
          <button type="button" className="pb-btn pb-btn-quiet pb-btn-sm" onClick={onClose}>
            关闭
          </button>
        </div>

        {loading && <p className="pb-caption" style={{ padding: '12px 4px' }}>正在加载推送目标…</p>}
        {!loading && targets.length === 0 && (
          <p className="pb-caption" style={{ padding: '12px 4px' }}>
            还没有推送目标。到「设置 → 推送与集成」添加一个（支持飞书文档 / Notion / Flomo）。
          </p>
        )}

        {targets.map(t => (
          <div key={t.id} className="push-row">
            <div className="ver-info">
              <span>
                <strong>{t.name}</strong>
                <span className="pb-caption" style={{ marginLeft: 8 }}>
                  {TYPE_LABELS[t.type] || t.type}
                  {!t.enabled && ' · 已停用'}
                </span>
              </span>
              <span className="pb-caption">
                {t.last_error
                  ? `上次出错：${t.last_error}`
                  : t.last_check_at
                    ? `上次验证 ${formatDateTime(t.last_check_at)}`
                    : '还没验证过'}
              </span>
            </div>
            <button
              type="button"
              className="pb-btn pb-btn-outline pb-btn-sm"
              disabled={busyId !== null || !t.enabled}
              onClick={() => handlePush(t)}
            >
              {busyId === t.id ? '推送中…' : '推送'}
            </button>
          </div>
        ))}

        {lastLink && (
          <p className="pb-caption" style={{ padding: '8px 4px' }}>
            刚推过去一份：
            <button
              type="button"
              className="pb-btn pb-btn-quiet pb-btn-sm"
              onClick={() => openLink(lastLink.url)}
            >
              打开{TYPE_LABELS[lastLink.type] || '文档'}
            </button>
          </p>
        )}

        {records.length > 0 && (
          <>
            <p className="pb-caption" style={{ marginTop: 12, marginBottom: 4 }}>这篇的推送记录</p>
            {records.map(r => (
              <div key={r.id} className="push-record">
                <span>{formatDateTime(r.created_at)}</span>
                <span className={r.status === 'ok' ? 'pb-ok' : 'pb-err'}>
                  {r.status === 'ok' ? '成功' : `失败：${r.error || ''}`}
                </span>
              </div>
            ))}
          </>
        )}
      </div>
    </div>
  )
}

export default PushSheet
