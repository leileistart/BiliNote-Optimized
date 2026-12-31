import { FC, useMemo, useState } from 'react'
import toast from 'react-hot-toast'
import { previewBatch, createBatch } from '@/services/batches'
import {
  resolvePlaylist,
  submitPlaylist,
  type PlaylistItem,
  type PlaylistMode,
  type PlaylistResolveResult,
} from '@/services/playlist'

/**
 * FR-34 / FR-35 · 批量入队抽屉（工作台入口）。
 *
 * 模式一「批量粘贴」：多行混排 → preview 清单 → 确认 → 建批次。
 * 模式二「收藏夹整批」：粘贴收藏夹/播放列表链接 → resolve 清单
 *   → 勾选 + 产出模式（默认全选/完整笔记）→ 两道闸确认 → submit。
 */

const THRESHOLD_CONFIRM = 20  // 闸二阈值：超过需要二次确认
const MAX_ITEMS = 500

const fmtDuration = (sec?: number) => {
  if (!sec || !Number.isFinite(sec) || sec <= 0) return ''
  const m = Math.floor(sec / 60)
  const s = Math.floor(sec % 60)
  return `${m}:${String(s).padStart(2, '0')}`
}

interface Props {
  onClose: () => void
}

const BatchSheet: FC<Props> = ({ onClose }) => {
  const [tab, setTab] = useState<'paste' | 'playlist'>('paste')

  // ---- 模式一：批量粘贴 ----
  const [pasteText, setPasteText] = useState('')
  const [preview, setPreview] = useState<{
    processable: number
    duplicates: number
    unsupported: Array<{ line: string; reason: string }>
    items: Array<{ video_url: string; platform: string; video_id: string }>
  } | null>(null)
  const [pasting, setPasting] = useState(false)

  // ---- 模式二：收藏夹 ----
  const [playlistUrl, setPlaylistUrl] = useState('')
  const [resolving, setResolving] = useState(false)
  const [playlist, setPlaylist] = useState<PlaylistResolveResult | null>(null)
  const [modes, setModes] = useState<Record<string, PlaylistMode>>({})
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const [skipExisting, setSkipExisting] = useState(false)

  // ---- 两道闸 ----
  const [gateOpen, setGateOpen] = useState(false)
  const [gatePasteOpen, setGatePasteOpen] = useState(false)
  const [longAck, setLongAck] = useState(false)  // 闸二：数量超限确认
  const [submitting, setSubmitting] = useState(false)

  // ---- 粘贴批次 ----
  const handlePreview = async () => {
    if (!pasteText.trim()) return
    setPasting(true)
    try {
      const result = await previewBatch(pasteText)
      setPreview(result)
    } catch (err: any) {
      toast.error(err?.msg || '解析失败')
    } finally {
      setPasting(false)
    }
  }

  const handleCreatePasteBatch = async () => {
    if (!preview || preview.processable === 0) return
    setSubmitting(true)
    try {
      await createBatch({
        name: `粘贴批次 ${new Date().toLocaleDateString('zh-CN')}`,
        items: preview.items.map(i => ({ video_url: i.video_url, platform: i.platform })),
      })
      toast.success(`已入队 ${preview.processable} 条`)
      onClose()
    } catch (err: any) {
      toast.error(err?.msg || '入队失败')
    } finally {
      setSubmitting(false)
    }
  }

  // ---- 收藏夹 ----
  const handleResolve = async () => {
    if (!playlistUrl.trim()) return
    setResolving(true)
    try {
      const result = await resolvePlaylist(playlistUrl.trim())
      setPlaylist(result)
      // D-08：默认全选（invalid 除外），产出模式默认完整笔记
      const sel = new Set<string>()
      const modeMap: Record<string, PlaylistMode> = {}
      for (const item of result.items) {
        if (!item.invalid) {
          sel.add(item.video_id)
          modeMap[item.video_id] = 'full'
        }
      }
      setSelected(sel)
      setModes(modeMap)
    } catch (err: any) {
      toast.error(err?.msg || '展开失败')
    } finally {
      setResolving(false)
    }
  }

  const validItems = useMemo(
    () => (playlist?.items || []).filter(i => !i.invalid),
    [playlist],
  )

  const counts = useMemo(() => {
    let full = 0
    let verbatim = 0
    for (const item of validItems) {
      if (!selected.has(item.video_id)) continue
      const mode = modes[item.video_id] || 'full'
      if (mode === 'full') full += 1
      else if (mode === 'verbatim_only') verbatim += 1
    }
    return { full, verbatim, total: full + verbatim }
  }, [validItems, selected, modes])

  const handleSelectAll = () => setSelected(new Set(validItems.map(i => i.video_id)))
  const handleSelectUnprocessed = () =>
    setSelected(new Set(validItems.filter(i => !i.existing_document_id).map(i => i.video_id)))
  const handleClear = () => setSelected(new Set())

  const openGate = () => {
    if (counts.total === 0) {
      toast.error('请至少勾选一条')
      return
    }
    setLongAck(false)
    setGateOpen(true)
  }

  const handleSubmit = async () => {
    if (!playlist) return
    setSubmitting(true)
    try {
      const items = validItems
        .filter(i => selected.has(i.video_id))
        .map(i => ({
          video_id: i.video_id,
          title: i.title,
          duration: i.duration,
          mode: (modes[i.video_id] || 'full') as PlaylistMode,
        }))
      await submitPlaylist({
        platform: playlist.platform,
        source_url: playlistUrl.trim(),
        title: `收藏夹：${playlist.title}`,
        items,
        collection_name: `收藏夹：${playlist.title}`,
        skip_existing: skipExisting,
      })
      toast.success(`已入队 ${items.length} 条（跑完会自动归入合集）`)
      onClose()
    } catch (err: any) {
      toast.error(err?.msg || '提交失败')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="sheet">
      <div className="scrim" onClick={onClose} />
      <div className="panel">
        <div className="panel-head">
          <div>
            <h2 className="pb-title-m">批量入队</h2>
            <p className="pb-caption">多行粘贴一批链接，或展开收藏夹 / 播放列表整批处理。</p>
          </div>
          <button type="button" className="pb-btn pb-btn-quiet pb-btn-sm" onClick={onClose}>
            关闭
          </button>
        </div>

        <div className="pb-seg" role="group" aria-label="批量模式">
          <button type="button" aria-pressed={tab === 'paste'} onClick={() => setTab('paste')}>
            批量粘贴
          </button>
          <button type="button" aria-pressed={tab === 'playlist'} onClick={() => setTab('playlist')}>
            收藏夹整批
          </button>
        </div>

        {tab === 'paste' && (
          <>
            <textarea
              className="batch-textarea"
              rows={6}
              value={pasteText}
              placeholder={'每行一条，也可以直接粘贴分享文案（链接会自动提取）。\n支持哔哩哔哩 / YouTube / 小红书 / 抖音 / 快手 / 西瓜视频。'}
              onChange={e => setPasteText(e.target.value)}
            />
            <div className="batch-opts">
              <button
                type="button"
                className="pb-btn pb-btn-outline pb-btn-sm"
                disabled={pasting || !pasteText.trim()}
                onClick={handlePreview}
              >
                {pasting ? '解析中…' : '解析清单'}
              </button>
              {preview && (
                <span className="pb-caption">
                  共 {preview.total_lines} 行 · 可处理 <b className="pb-num">{preview.processable}</b> 条
                  {preview.duplicates > 0 ? ` · 重复跳过 ${preview.duplicates}` : ''}
                  {preview.unsupported.length > 0 ? ` · 不支持 ${preview.unsupported.length}` : ''}
                </span>
              )}
            </div>

            {preview && preview.unsupported.length > 0 && (
              <div className="batch-unsupported">
                <p className="pb-caption">以下 {preview.unsupported.length} 行不会被处理：</p>
                {preview.unsupported.map((u, i) => (
                  <div key={i} className="row">
                    <span className="ln">{u.line}</span>
                    <span className="rs">{u.reason}</span>
                  </div>
                ))}
              </div>
            )}

            {preview && preview.processable > 0 && (
              <button
                type="button"
                className="pb-btn pb-btn-solid"
                disabled={submitting}
                onClick={() => setGatePasteOpen(true)}
              >
                加入队列（{preview.processable} 条）
              </button>
            )}
          </>
        )}

        {tab === 'playlist' && (
          <>
            <div className="field">
              <input
                value={playlistUrl}
                onChange={e => setPlaylistUrl(e.target.value)}
                placeholder="B站收藏夹：space.bilibili.com/<mid>/favlist?fid=...　YouTube 播放列表：youtube.com/playlist?list=..."
              />
            </div>
            <div className="batch-opts">
              <button
                type="button"
                className="pb-btn pb-btn-outline pb-btn-sm"
                disabled={resolving || !playlistUrl.trim()}
                onClick={handleResolve}
              >
                {resolving ? '展开中…' : '展开清单'}
              </button>
              <label className="chk-inline">
                <input type="checkbox" checked={skipExisting} onChange={e => setSkipExisting(e.target.checked)} />
                跳过已有笔记的条目
              </label>
            </div>

            {playlist && (
              <>
                <div className="batch-pl-head">
                  <b>{playlist.title}</b>
                  <span className="pb-caption">{playlist.owner} · {playlist.total} 条</span>
                  <div className="batch-quick">
                    <button type="button" className="pb-btn pb-btn-quiet pb-btn-sm" onClick={handleSelectAll}>全选</button>
                    <button type="button" className="pb-btn pb-btn-quiet pb-btn-sm" onClick={handleSelectUnprocessed}>全选未生成过的</button>
                    <button type="button" className="pb-btn pb-btn-quiet pb-btn-sm" onClick={handleClear}>清空</button>
                  </div>
                </div>

                <div className="batch-pl-list">
                  {playlist.items.map(item => (
                    <div key={item.video_id} className={`batch-pl-row ${item.invalid ? 'invalid' : ''}`}>
                      <input
                        type="checkbox"
                        disabled={item.invalid}
                        checked={selected.has(item.video_id)}
                        onChange={e => {
                          const next = new Set(selected)
                          if (e.target.checked) next.add(item.video_id)
                          else next.delete(item.video_id)
                          setSelected(next)
                        }}
                      />
                      <span className="tt" title={item.invalid ? item.invalid_reason : item.title}>
                        {item.title}
                      </span>
                      <span className="pb-caption">{item.owner}</span>
                      <span className="pb-num">{fmtDuration(item.duration)}</span>
                      {item.existing_document_id && <span className="batch-tag ok">已生成</span>}
                      {item.invalid && <span className="batch-tag warn">失效</span>}
                      <select
                        value={modes[item.video_id] || 'full'}
                        disabled={item.invalid || !selected.has(item.video_id)}
                        onChange={e => setModes({ ...modes, [item.video_id]: e.target.value as PlaylistMode })}
                      >
                        <option value="full">完整笔记</option>
                        <option value="verbatim_only">仅转写原文</option>
                        <option value="skip">跳过</option>
                      </select>
                    </div>
                  ))}
                </div>

                <div className="batch-summary">
                  <span>
                    将生成完整笔记 <b className="pb-num">{counts.full}</b> 条 · 仅转写{' '}
                    <b className="pb-num">{counts.verbatim}</b> 条 · 合计{' '}
                    <b className="pb-num">{counts.total}</b> 条
                    {counts.total > 100 ? '（超过 100 条，建议分批）' : ''}
                  </span>
                  <button
                    type="button"
                    className="pb-btn pb-btn-solid pb-btn-sm"
                    disabled={submitting || counts.total === 0}
                    onClick={openGate}
                  >
                    加入队列
                  </button>
                </div>
              </>
            )}
          </>
        )}

        {/* 闸一（粘贴）：入队前确认 */}
        {gatePasteOpen && preview && (
          <div className="pb-modal-scrim" role="dialog" aria-modal="true">
            <div className="pb-modal" onClick={e => e.stopPropagation()}>
              <div className="pb-modal-head">
                <h2>确认入队</h2>
                <button type="button" className="pb-btn pb-btn-quiet pb-btn-sm" onClick={() => setGatePasteOpen(false)}>
                  取消
                </button>
              </div>
              <div className="pb-modal-body">
                <p>即将入队 <b>{preview.processable}</b> 条任务，串行执行，生成参数跟随当前页面设置。</p>
                <p className="pb-caption">耗时取决于字幕是否可得；进入队列后可在「处理队列 → 批次」里暂停 / 继续。</p>
              </div>
              <div className="pb-modal-foot">
                <button type="button" className="pb-btn pb-btn-quiet pb-btn-sm" onClick={() => setGatePasteOpen(false)}>
                  取消
                </button>
                <button
                  type="button"
                  className="pb-btn pb-btn-solid pb-btn-sm"
                  disabled={submitting}
                  onClick={async () => {
                    setGatePasteOpen(false)
                    await handleCreatePasteBatch()
                  }}
                >
                  确认入队
                </button>
              </div>
            </div>
          </div>
        )}

        {/* 闸一 + 闸二（收藏夹）：确认框 */}
        {gateOpen && playlist && (
          <div className="pb-modal-scrim" role="dialog" aria-modal="true">
            <div className="pb-modal" onClick={e => e.stopPropagation()}>
              <div className="pb-modal-head">
                <h2>确认入队</h2>
                <button type="button" className="pb-btn pb-btn-quiet pb-btn-sm" onClick={() => setGateOpen(false)}>
                  取消
                </button>
              </div>
              <div className="pb-modal-body">
                <p>
                  完整笔记 <b>{counts.full}</b> 条 · 仅转写 <b>{counts.verbatim}</b> 条 · 跳过{' '}
                  <b>{playlist.total - counts.total}</b> 条 · 即将归入合集「收藏夹：{playlist.title}」
                </p>
                {counts.total > THRESHOLD_CONFIRM && (
                  <label className="chk-inline long-ack">
                    <input
                      type="checkbox"
                      checked={longAck}
                      onChange={e => setLongAck(e.target.checked)}
                    />
                    我知道需要较长时间（缺字幕时需逐条转写，可能数小时）
                  </label>
                )}
                <p className="pb-caption">
                  预计耗时：字幕可得时很快；需转写时按视频时长估算。跑完自动归入合集。
                </p>
              </div>
              <div className="pb-modal-foot">
                <button type="button" className="pb-btn pb-btn-quiet pb-btn-sm" onClick={() => setGateOpen(false)}>
                  取消
                </button>
                <button
                  type="button"
                  className="pb-btn pb-btn-solid pb-btn-sm"
                  disabled={submitting || (counts.total > THRESHOLD_CONFIRM && !longAck)}
                  onClick={async () => {
                    setGateOpen(false)
                    await handleSubmit()
                  }}
                >
                  确认入队
                </button>
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}

export default BatchSheet
