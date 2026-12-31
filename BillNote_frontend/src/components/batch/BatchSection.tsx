import { FC, useCallback, useEffect, useState } from 'react'
import toast from 'react-hot-toast'
import { formatDateTime } from '@/lib/workspace'
import {
  listBatches,
  getBatch,
  pauseBatch,
  resumeBatch,
  cancelBatch,
  retryBatchFailed,
  deleteBatch,
  type BatchItem,
  type BatchEntry,
} from '@/services/batches'

/**
 * FR-34 · 批次分区（队列页）。
 *
 * 卡片：名称、进度 done/total · 失败 N、暂停/继续/取消/重试失败/删除；
 * 点开看条目列表（状态、可跳详情）。3 秒轮询，与任务区同节奏。
 */

const STATUS_META: Record<string, { label: string; tone: string }> = {
  pending: { label: '排队', tone: 'muted' },
  running: { label: '进行中', tone: 'ok' },
  paused: { label: '已暂停 · 可继续', tone: 'warn' },
  done: { label: '已完成', tone: 'ok' },
  cancelled: { label: '已取消', tone: 'muted' },
}

const BatchCard: FC<{
  batch: BatchItem
  onChange: () => void
  onOpenEntries: (id: number) => void
}> = ({ batch, onChange, onOpenEntries }) => {
  const [busy, setBusy] = useState(false)
  const meta = STATUS_META[batch.status] || STATUS_META.pending
  const pct = batch.total > 0 ? Math.round(((batch.done + batch.failed + batch.skipped) / batch.total) * 100) : 0

  const act = async (fn: () => Promise<unknown>, successMsg?: string) => {
    setBusy(true)
    try {
      await fn()
      if (successMsg) toast.success(successMsg)
      onChange()
    } catch (err: any) {
      toast.error(err?.msg || '操作失败')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="batch-card">
      <div className="batch-head">
        <div className="batch-title">
          <b>{batch.name}</b>
          <span className={`batch-tag ${meta.tone}`}>{meta.label}</span>
        </div>
        <span className="pb-caption">{formatDateTime(batch.created_at)}</span>
      </div>
      <div className="batch-progress">
        <span className="track">
          <span className="fill" style={{ width: `${pct}%` }} />
        </span>
        <span className="pb-num">
          {batch.done}/{batch.total}
          {batch.failed > 0 ? ` · 失败 ${batch.failed}` : ''}
          {batch.skipped > 0 ? ` · 跳过 ${batch.skipped}` : ''}
        </span>
      </div>
      <div className="batch-acts">
        {(batch.status === 'running' || batch.status === 'pending') && (
          <button type="button" className="pb-btn pb-btn-quiet pb-btn-sm" disabled={busy}
            onClick={() => act(() => pauseBatch(batch.id), '批次已暂停：运行中的会跑完')}>
            暂停
          </button>
        )}
        {(batch.status === 'paused' || batch.status === 'pending') && (
          <button type="button" className="pb-btn pb-btn-outline pb-btn-sm" disabled={busy}
            onClick={() => act(() => resumeBatch(batch.id), '批次已继续')}>
            继续
          </button>
        )}
        {batch.status === 'running' && (
          <button type="button" className="pb-btn pb-btn-quiet pb-btn-sm" disabled={busy}
            onClick={() => { if (window.confirm('取消批次？剩余条目不再执行（运行中的不受影响）。')) act(() => cancelBatch(batch.id), '批次已取消') }}>
            取消
          </button>
        )}
        {batch.failed > 0 && ['paused', 'done', 'cancelled'].includes(batch.status) && (
          <button type="button" className="pb-btn pb-btn-outline pb-btn-sm" disabled={busy}
            onClick={() => act(() => retryBatchFailed(batch.id), '失败条目已重新排队')}>
            重试失败
          </button>
        )}
        {['done', 'cancelled'].includes(batch.status) && (
          <button type="button" className="pb-btn pb-btn-quiet pb-btn-sm" disabled={busy}
            onClick={() => { if (window.confirm('删除批次记录？已生成的笔记不受影响。')) act(() => deleteBatch(batch.id), '批次已删除') }}>
            删除
          </button>
        )}
        <button type="button" className="pb-btn pb-btn-quiet pb-btn-sm" onClick={() => onOpenEntries(batch.id)}>
          条目
        </button>
      </div>
    </div>
  )
}

const EntriesSheet: FC<{ batchId: number; onClose: () => void }> = ({ batchId, onClose }) => {
  const [batch, setBatch] = useState<BatchItem | null>(null)

  useEffect(() => {
    let alive = true
    const load = async () => {
      try {
        const data = await getBatch(batchId)
        if (alive) setBatch(data)
      } catch {
        /* 轮询失败不打扰 */
      }
    }
    load()
    const timer = window.setInterval(load, 3000)
    return () => {
      alive = false
      window.clearInterval(timer)
    }
  }, [batchId])

  const statusLabelOf = (s: string) => {
    const map: Record<string, string> = {
      PENDING: '排队中', PARSING: '解析中', DOWNLOADING: '下载中', TRANSCRIBING: '转写中',
      SUMMARIZING: '总结中', FORMATTING: '排版中', SAVING: '保存中', SUCCESS: '完成',
      FAILED: '失败', INTERRUPTED: '中断', CANCELLED: '已取消', SKIPPED_EXISTING: '已跳过（已有笔记）',
    }
    return map[s] || s
  }

  return (
    <div className="sheet">
      <div className="scrim" onClick={onClose} />
      <div className="panel">
        <div className="panel-head">
          <div>
            <h2 className="pb-title-m">批次条目 · {batch?.name || ''}</h2>
            <p className="pb-caption">单条任务的处理、重试与删除回到任务区操作，这里只看进度。</p>
          </div>
          <button type="button" className="pb-btn pb-btn-quiet pb-btn-sm" onClick={onClose}>
            关闭
          </button>
        </div>
        {(batch?.entries || []).map(e => (
          <div key={e.task_id} className="batch-entry">
            <span className="ix pb-num">#{e.seq}</span>
            <div className="tt">
              <span>{e.title || e.video_url}</span>
              {e.error_message && <span className="pb-caption err">{e.error_message}</span>}
            </div>
            <span className="st">{statusLabelOf(e.status)}</span>
          </div>
        ))}
        {batch && (batch.entries || []).length === 0 && (
          <p className="pb-caption">这个批次没有条目。</p>
        )}
      </div>
    </div>
  )
}

const BatchSection: FC = () => {
  const [batches, setBatches] = useState<BatchItem[]>([])
  const [entriesId, setEntriesId] = useState<number | null>(null)

  const refresh = useCallback(async () => {
    try {
      setBatches(await listBatches())
    } catch {
      /* 轮询失败不打扰 */
    }
  }, [])

  useEffect(() => {
    refresh()
    const timer = window.setInterval(refresh, 3000)
    return () => window.clearInterval(timer)
  }, [refresh])

  if (batches.length === 0) return null

  return (
    <section className="batch-section">
      <div className="sub-head-row">
        <h2 className="pb-title-m">批次</h2>
        <span className="pb-caption">多行粘贴 / 收藏夹整批的编排队列</span>
      </div>
      <div className="batch-grid">
        {batches.map(b => (
          <BatchCard key={b.id} batch={b} onChange={refresh} onOpenEntries={setEntriesId} />
        ))}
      </div>
      {entriesId !== null && <EntriesSheet batchId={entriesId} onClose={() => setEntriesId(null)} />}
    </section>
  )
}

export default BatchSection
