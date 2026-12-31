import { FC, useEffect, useMemo, useState } from 'react'
import toast from 'react-hot-toast'
import {
  createPreset,
  deletePreset,
  exportPresets,
  importPresets,
  listPresets,
  updatePreset,
  type Preset,
} from '@/services/preset'
import { useModelStore } from '@/store/modelStore'

/**
 * FR-21 · 生成预设管理（设置 → 生成预设）。
 *
 * 预设 = 一次生成的全部可调参数的命名快照（D-11：不含笔记类型）。
 * 内置 4 个只读可复制；导入校验未知枚举报条目序号。
 */

const FORMAT_OPTIONS = [
  { key: 'toc', label: '目录' },
  { key: 'link', label: '原片定位（时间戳）' },
  { key: 'screenshot', label: '原片截图' },
]

interface Draft {
  id: number | null
  name: string
  description: string
  note_depth: 'brief' | 'standard'
  model_name: string
  format: string[]
  extras: string
}

const emptyDraft = (): Draft => ({
  id: null,
  name: '',
  description: '',
  note_depth: 'standard',
  model_name: '',
  format: ['toc', 'link'],
  extras: '',
})

const PresetsPage: FC = () => {
  const [presets, setPresets] = useState<Preset[]>([])
  const [loading, setLoading] = useState(true)
  const [draft, setDraft] = useState<Draft | null>(null)
  const [saving, setSaving] = useState(false)
  const modelList = useModelStore(state => state.modelList)
  const loadEnabledModels = useModelStore(state => state.loadEnabledModels)

  const load = async () => {
    try {
      setPresets(await listPresets())
    } catch (error: any) {
      toast.error(error?.msg || error?.message || '加载预设失败')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadEnabledModels()
    load()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const builtinCount = useMemo(() => presets.filter(p => p.builtin).length, [presets])

  const saveDraft = async () => {
    if (!draft) return
    setSaving(true)
    try {
      const payload = {
        name: draft.name.trim(),
        description: draft.description.trim(),
        note_depth: draft.note_depth,
        model_name: draft.model_name || null,
        format: draft.format,
        extras: draft.extras.trim(),
      }
      if (draft.id) {
        await updatePreset(draft.id, payload)
        toast.success('预设已更新')
      } else {
        await createPreset(payload)
        toast.success('预设已保存')
      }
      setDraft(null)
      await load()
    } catch (error: any) {
      toast.error(error?.msg || error?.message || '保存失败')
    } finally {
      setSaving(false)
    }
  }

  const startEdit = (preset: Preset) => {
    setDraft({
      id: preset.builtin ? null : preset.id,
      name: preset.builtin ? `${preset.name} 副本` : preset.name,
      description: preset.description || '',
      note_depth: preset.note_depth === 'brief' ? 'brief' : 'standard',
      model_name: preset.model_name || '',
      format: (preset.format || []).filter(f => f !== 'summary'),
      extras: preset.extras || '',
    })
  }

  return (
    <div className="pb-set-presets">
      <div className="pb-set-block">
        <div className="pb-set-head">
          <div>
            <h2 className="pb-title-m">生成预设</h2>
            <p className="pb-caption">
              一套「怎么读」的快照：详略、模型、输出项、自定义要求。内置 {builtinCount}
              个只读可复制；改动只影响套用后的新任务。
            </p>
          </div>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <button
              type="button"
              className="pb-btn pb-btn-outline pb-btn-sm"
              onClick={() => setDraft(emptyDraft())}
            >
              ＋ 新建预设
            </button>
            <button
              type="button"
              className="pb-btn pb-btn-quiet pb-btn-sm"
              onClick={async () => {
                try {
                  const data = await exportPresets()
                  const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' })
                  const url = URL.createObjectURL(blob)
                  const a = document.createElement('a')
                  a.href = url
                  a.download = `pageboy-presets-${new Date().toISOString().slice(0, 10)}.json`
                  a.click()
                  URL.revokeObjectURL(url)
                } catch (error: any) {
                  toast.error(error?.msg || '导出失败')
                }
              }}
            >
              导出 JSON
            </button>
            <label className="pb-btn pb-btn-quiet pb-btn-sm" style={{ cursor: 'pointer' }}>
              导入 JSON
              <input
                type="file"
                accept="application/json"
                className="hidden"
                onChange={async e => {
                  const file = e.target.files?.[0]
                  e.target.value = ''
                  if (!file) return
                  try {
                    const text = await file.text()
                    const parsed = JSON.parse(text)
                    const items: any[] = Array.isArray(parsed) ? parsed : parsed.presets || []
                    if (!Array.isArray(items)) throw new Error('文件格式不对：应包含 presets 数组')
                    const result = await importPresets(items)
                    toast.success(
                      `导入完成：成功 ${result.imported} 条，跳过 ${result.skipped} 条，拒绝 ${result.rejected.length} 条` +
                        (result.rejected.length
                          ? `（${result.rejected.map((r: any) => `第 ${r.index + 1} 条：${r.reason}`).join('；')}）`
                          : ''),
                    )
                    await load()
                  } catch (error: any) {
                    toast.error(error?.msg || error?.message || '导入失败')
                  }
                }}
              />
            </label>
          </div>
        </div>

        {loading ? (
          <p className="pb-caption">正在加载…</p>
        ) : (
          <div className="preset-grid">
            {presets.map(p => (
              <div key={p.id} className="preset-card">
                <div className="hd">
                  <b>{p.name}</b>
                  {p.builtin && <span className="preset-tag">内置</span>}
                </div>
                {p.description && <p className="desc">{p.description}</p>}
                <p className="meta pb-caption">
                  {p.note_depth === 'brief' ? '简略' : '完整'} · {p.model_name || '默认模型'} ·{' '}
                  {(p.format || []).length > 0
                    ? (p.format || [])
                        .map(f => FORMAT_OPTIONS.find(o => o.key === f)?.label || f)
                        .join(' / ')
                    : '无输出项'}
                </p>
                {p.extras && <p className="extras pb-caption">要求：{p.extras}</p>}
                <div className="acts">
                  <button type="button" className="pb-btn pb-btn-quiet pb-btn-sm" onClick={() => startEdit(p)}>
                    {p.builtin ? '复制' : '编辑'}
                  </button>
                  {!p.builtin && (
                    <button
                      type="button"
                      className="pb-btn pb-btn-quiet pb-btn-sm"
                      onClick={async () => {
                        if (!window.confirm(`删除预设「${p.name}」？`)) return
                        try {
                          await deletePreset(p.id)
                          toast.success('已删除')
                          await load()
                        } catch (error: any) {
                          toast.error(error?.msg || '删除失败')
                        }
                      }}
                    >
                      删除
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* 新建 / 编辑表单（居中弹窗） */}
      {draft && (
        <div className="pb-modal-scrim" role="dialog" aria-modal="true" aria-label="编辑预设">
          <div className="pb-modal" onClick={e => e.stopPropagation()}>
            <div className="pb-modal-head">
              <h2>{draft.id ? '编辑预设' : '新建预设'}</h2>
              <button type="button" className="pb-btn pb-btn-quiet pb-btn-sm" onClick={() => setDraft(null)}>
                取消
              </button>
            </div>
            <div className="pb-modal-body">
              <div className="field">
                <label htmlFor="pp-name">名称（≤20 字）</label>
                <input
                  id="pp-name"
                  value={draft.name}
                  maxLength={20}
                  onChange={e => setDraft({ ...draft, name: e.target.value })}
                  placeholder="如：课程精学"
                />
              </div>
              <div className="field">
                <label htmlFor="pp-desc">什么时候用它（≤60 字）</label>
                <input
                  id="pp-desc"
                  value={draft.description}
                  maxLength={60}
                  onChange={e => setDraft({ ...draft, description: e.target.value })}
                  placeholder="如：课程、教程、实操演示"
                />
              </div>
              <div className="field">
                <label>笔记详略</label>
                <div className="choice-grid two">
                  {[
                    { value: 'brief' as const, label: '简略', desc: '只留核心结论与关键步骤' },
                    { value: 'standard' as const, label: '完整', desc: '保留论证、例子与操作步骤' },
                  ].map(item => (
                    <button
                      key={item.value}
                      type="button"
                      className="choice"
                      aria-pressed={draft.note_depth === item.value}
                      onClick={() => setDraft({ ...draft, note_depth: item.value })}
                    >
                      <div className="k">{item.label}</div>
                      <div className="d">{item.desc}</div>
                    </button>
                  ))}
                </div>
              </div>
              <div className="field">
                <label htmlFor="pp-model">模型</label>
                <select
                  id="pp-model"
                  value={draft.model_name}
                  onChange={e => setDraft({ ...draft, model_name: e.target.value })}
                >
                  <option value="">跟随默认模型</option>
                  {modelList.map(m => (
                    <option key={`${m.provider_id}-${m.model_name}`} value={m.model_name}>
                      {m.model_name}
                    </option>
                  ))}
                </select>
              </div>
              <div className="field">
                <label>输出项（结构件，开关说了算）</label>
                <div className="opt-row">
                  {FORMAT_OPTIONS.map(item => (
                    <label key={item.key} className="chk-inline">
                      <input
                        type="checkbox"
                        checked={draft.format.includes(item.key)}
                        onChange={e =>
                          setDraft({
                            ...draft,
                            format: e.target.checked
                              ? [...draft.format, item.key]
                              : draft.format.filter(f => f !== item.key),
                          })
                        }
                      />
                      {item.label}
                    </label>
                  ))}
                </div>
              </div>
              <div className="field">
                <label htmlFor="pp-extras">自定义要求（≤500 字，可选）</label>
                <textarea
                  id="pp-extras"
                  value={draft.extras}
                  maxLength={500}
                  rows={3}
                  onChange={e => setDraft({ ...draft, extras: e.target.value })}
                  placeholder="例如：重点保留代码片段与命令；按议题分段，提炼决议与待办"
                />
                <p className="pb-caption">
                  只能决定侧重什么、讲给谁、用什么语气、追加什么小节；章节结构、时间戳、截图由详略与输出项开关决定。
                </p>
              </div>
            </div>
            <div className="pb-modal-foot">
              <button type="button" className="pb-btn pb-btn-quiet pb-btn-sm" onClick={() => setDraft(null)}>
                取消
              </button>
              <button
                type="button"
                className="pb-btn pb-btn-solid pb-btn-sm"
                disabled={saving || !draft.name.trim()}
                onClick={saveDraft}
              >
                {saving ? '保存中…' : '保存'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

export default PresetsPage
