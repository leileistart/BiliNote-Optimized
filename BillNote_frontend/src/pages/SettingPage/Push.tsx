import { FC, useEffect, useState } from 'react'
import toast from 'react-hot-toast'
import { formatDateTime } from '@/lib/workspace'
import { openExternalUrl } from '@/services/desktop'
import {
  listTargets,
  createTarget,
  updateTarget,
  deleteTarget,
  testTarget,
  listPushRecords,
  type PushRecordItem,
  type PushTarget,
  type PushTargetType,
} from '@/services/push'

/**
 * FR-30 · 推送与集成（设置 → 推送与集成）。
 *
 * 三种目标：飞书文档 / Notion / Flomo。
 * 凭据只落本地库、永不回显——编辑时凭据输入框留空 = 不改；接口只回前 4 位摘要。
 */

const TYPE_META: Record<PushTargetType, { label: string; desc: string; badge?: string }> = {
  feishu: { label: '飞书云文档', desc: '每次推送在飞书云空间新建一篇 docx 文档；需先在开放平台建一个自建应用（约 5 分钟，按向导 6 步）' },
  feishu_bot: { label: '飞书群消息', badge: '最简 · 30 秒', desc: '把笔记发到飞书群：只需粘贴群机器人 Webhook，不用去开放平台建应用' },
  notion: { label: 'Notion', desc: '推送到 Notion 数据库（按 schema 映射）或指定页面下' },
  flomo: { label: 'Flomo', desc: '走 Flomo「API 写入」Webhook，只送标题 + 要点' },
}

/** 每种类型的字段定义：secret=true 的进凭据（不回显），否则是普通配置 */
interface FieldDef {
  key: string
  label: string
  secret: boolean
  placeholder?: string
  optional?: boolean
}

const FIELDS: Record<PushTargetType, FieldDef[]> = {
  feishu: [
    { key: 'app_id', label: 'App ID', secret: false, placeholder: 'cli_ 开头的一串；也可以在上面快捷粘贴区整段粘贴，自动识别' },
    { key: 'app_secret', label: 'App Secret（凭据）', secret: true, placeholder: '留空 = 不修改' },
    { key: 'folder_token', label: '云空间文件夹（可选）', secret: false, optional: true, placeholder: '粘贴文件夹链接，或只填 token；留空 = 应用根目录' },
  ],
  feishu_bot: [
    { key: 'webhook', label: '群机器人 Webhook 地址（凭据）', secret: true, placeholder: 'https://open.feishu.cn/open-apis/bot/v2/hook/…' },
  ],
  notion: [
    { key: 'database_id', label: 'Database ID 或 Page ID（二选一）', secret: false, optional: true, placeholder: '32 位串，取自链接' },
    { key: 'integration_token', label: 'Integration Token（凭据）', secret: true, placeholder: 'ntn_xxx / secret_xxx；留空 = 不修改' },
  ],
  flomo: [
    { key: 'webhook', label: 'Webhook 地址（凭据）', secret: true, placeholder: 'https://flomo.app/ok/xxxx；留空 = 不修改' },
  ],
}

import { parseFeishuPaste } from '@/lib/pushPaste'

interface Draft {
  id: number | null
  type: PushTargetType
  name: string
  values: Record<string, string>
}

const emptyDraft = (type: PushTargetType = 'feishu'): Draft => ({
  id: null,
  type,
  name: '',
  values: {},
})

const PushPage: FC = () => {
  const [targets, setTargets] = useState<PushTarget[]>([])
  const [records, setRecords] = useState<PushRecordItem[]>([])
  const [loading, setLoading] = useState(true)
  const [draft, setDraft] = useState<Draft | null>(null)
  const [smartText, setSmartText] = useState('')
  const [smartHint, setSmartHint] = useState('')
  const [saving, setSaving] = useState(false)
  const [testingId, setTestingId] = useState<number | null>(null)

  const openDraft = (next: Draft | null) => {
    setDraft(next)
    setSmartText('')
    setSmartHint('')
  }

  /** 飞书快捷粘贴：把凭证页整段文字粘进来，自动识别 App ID / App Secret / 文件夹链接 */
  const handleSmartPaste = (text: string) => {
    setSmartText(text)
    const found = parseFeishuPaste(text)
    if (!draft) return
    const values = { ...draft.values }
    const got: string[] = []
    if (found.app_id) {
      values.app_id = found.app_id
      got.push('App ID')
    }
    if (found.app_secret) {
      values.app_secret = found.app_secret
      got.push('App Secret')
    }
    if (found.folder_url) {
      values.folder_token = found.folder_url
      got.push('文件夹链接')
    }
    setDraft({ ...draft, values })
    if (got.length === 0) {
      setSmartHint('没识别到内容：请把开放平台「凭证与基础信息」页面上的 App ID 和 App Secret 一起复制粘贴进来。')
    } else {
      setSmartHint(
        `已识别：${got.join('、')}${found.app_secret ? '' : '（没找到 App Secret，点它旁边的「复制」按钮再粘一次即可）'}`,
      )
    }
  }

  const load = async () => {
    try {
      const [t, r] = await Promise.all([listTargets(), listPushRecords()])
      setTargets(t)
      setRecords(r)
    } catch (error: any) {
      toast.error(error?.msg || '加载推送目标失败')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    load()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const startEdit = (t: PushTarget) => {
    const values: Record<string, string> = {}
    for (const f of FIELDS[t.type]) {
      if (!f.secret) values[f.key] = String((t.config || {})[f.key] ?? '')
      // 凭据不回显，一律留空
    }
    openDraft({ id: t.id, type: t.type, name: t.name, values })
  }

  const saveDraft = async () => {
    if (!draft) return
    setSaving(true)
    try {
      const fields = FIELDS[draft.type]
      const config: Record<string, any> = {}
      const secret: Record<string, any> = {}
      let missing: string[] = []
      for (const f of fields) {
        const value = (draft.values[f.key] || '').trim()
        if (f.secret) {
          // 编辑时留空 = 不改凭据；新建时必填
          if (value) secret[f.key] = value
          else if (draft.id === null && !f.optional) missing.push(f.label)
        } else if (value || !f.optional) {
          config[f.key] = value
        }
      }
      if (!draft.name.trim()) {
        toast.error('名称不能为空')
        return
      }
      if (missing.length > 0) {
        toast.error(`请填写：${missing.join('、')}`)
        return
      }
      if (draft.id === null) {
        await createTarget(draft.type, draft.name.trim(), config, secret)
        toast.success('推送目标已保存')
      } else {
        // config 整体提交（含未改动的普通字段）；secret 只在填了才传
        await updateTarget(draft.id, {
          name: draft.name.trim(),
          config,
          ...(Object.keys(secret).length > 0 ? { secret } : {}),
        })
        toast.success('推送目标已更新')
      }
      openDraft(null)
      await load()
    } catch (error: any) {
      toast.error(error?.msg || '保存失败')
    } finally {
      setSaving(false)
    }
  }

  const TEST_OK: Record<PushTargetType, string> = {
    feishu: '测试通过：已在飞书云空间建了《书童推送测试》',
    feishu_bot: '测试通过：测试消息已发到群里，去群里看一下',
    notion: '测试通过：已在 Notion 里建了一条测试内容',
    flomo: '测试通过：已发一条测试便签',
  }

  const handleTest = async (t: PushTarget) => {
    setTestingId(t.id)
    try {
      const res = await testTarget(t.id)
      if (res?.warning) {
        toast(res.warning, { icon: '⚠️', duration: 6000 })
      } else {
        toast.success(TEST_OK[t.type] || `测试通过：已在${TYPE_META[t.type].label}里建了一条测试内容`)
      }
      await load()
    } catch (error: any) {
      const stage = error?.failure?.stage
      const hint =
        stage === 'auth'
          ? '（凭据无效或没有授权）'
          : stage === 'config'
            ? '（配置不完整，检查 ID / token）'
            : stage === 'network'
              ? '（网络不通或超时）'
              : ''
      toast.error(`${error?.msg || '测试失败'}${hint}`)
      await load()
    } finally {
      setTestingId(null)
    }
  }

  const handleDelete = async (t: PushTarget) => {
    if (!window.confirm(`删除推送目标「${t.name}」？其推送流水也会一并清除。`)) return
    try {
      await deleteTarget(t.id)
      toast.success('已删除')
      await load()
    } catch (error: any) {
      toast.error(error?.msg || '删除失败')
    }
  }

  return (
    <div className="pb-set-presets">
      <div className="pb-set-block">
        <div className="pb-set-head">
          <div>
            <h2 className="pb-title-m">推送与集成</h2>
            <p className="pb-caption">
              把整理好的笔记一键推到飞书 / Notion / Flomo。凭据只存在本机、永不回显；阅读页点「推送」即可使用。
            </p>
          </div>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            {(Object.keys(TYPE_META) as PushTargetType[]).map(type => (
              <button
                key={type}
                type="button"
                className="pb-btn pb-btn-outline pb-btn-sm"
                onClick={() => openDraft(emptyDraft(type))}
              >
                ＋ 新增{TYPE_META[type].label}
              </button>
            ))}
          </div>
        </div>

        {/* 两条路：30 秒群消息 / 5 分钟云文档 */}
        <details className="fold-toggle" style={{ margin: '4px 0 12px' }} open>
          <summary>飞书怎么接？两条路（推荐先用 30 秒的群消息）</summary>
          <ol className="wizard">
            <li>
              <b>飞书群消息（30 秒 · 最简）</b>：飞书里拉一个只有自己的群（当私人收件箱）→ 群设置 → 群机器人 → 添加机器人 → 自定义机器人 → 复制 Webhook 地址 → 点上方「＋ 新增飞书群消息」粘贴保存。推送的是一条消息（标题 + 要点 + 来源链接），<b>不建云文档</b>。
            </li>
            <li>
              <b>飞书云文档（约 5 分钟 · 产出是一篇文档）</b>：需要到飞书开放平台建一个自建应用（一次配好、长期复用），按下面「自建应用向导」操作；全程只要粘贴一次——把凭证页里的 App ID 和 App Secret 整段复制进表单的「快捷粘贴」区即可，不用自己找。
            </li>
          </ol>
        </details>

        {/* 飞书云文档 · 自建应用向导（6 步） */}
        <details className="fold-toggle" style={{ margin: '4px 0 12px' }}>
          <summary>飞书云文档 · 自建应用向导（6 步 · 约 5 分钟，只需做一次）</summary>
          <ol className="wizard">
            <li>打开 <button type="button" className="pb-btn pb-btn-quiet pb-btn-sm" onClick={() => openExternalUrl('https://open.feishu.cn/app').catch(() => window.open('https://open.feishu.cn/app', '_blank'))}>飞书开放平台 · 开发者后台</button>，点「创建企业自建应用」，起个名字（如「书童」）。</li>
            <li>进入应用 → 「权限管理」，开通两个权限：<code>docx:document</code>（查看、管理文档）、<code>drive:drive</code>（查看、管理云空间文件）。没开 <code>drive:drive</code> 的话，文档会落在应用空间、进不了你指定的文件夹。</li>
            <li>「安全设置」→ 重定向 URL 可留空；「版本管理与发布」→ 创建版本并发布（自建应用通常秒过）。改过权限后必须再发一次新版本才生效。</li>
            <li>「凭证与基础信息」→ 复制 App ID 与 App Secret，填进下面表单。</li>
            <li>（可选）想把文档存进指定文件夹：在飞书云空间建个文件夹，把浏览器地址栏的整条链接粘进表单即可（会自动截取 token）。</li>
            <li>保存后点目标卡片上的「测试」——飞书里出现《书童推送测试》文档即接通；若提示"没出现在指定文件夹里"，按第 2 步核对权限并重新发布版本。</li>
          </ol>
        </details>

        {loading ? (
          <p className="pb-caption">正在加载…</p>
        ) : targets.length === 0 ? (
          <p className="pb-caption">还没有推送目标。点上面按钮新增一个。</p>
        ) : (
          <div className="preset-grid">
            {targets.map(t => (
              <div key={t.id} className="preset-card">
                <div className="hd">
                  <b>{t.name}</b>
                  <span className="preset-tag">{TYPE_META[t.type]?.label || t.type}</span>
                  {!t.enabled && <span className="preset-tag warn">已停用</span>}
                </div>
                <p className="meta pb-caption">
                  {t.secret_configured ? '凭据已配置' : '凭据未配置'}
                  {t.last_check_at ? ` · 上次验证 ${formatDateTime(t.last_check_at)}` : ' · 从未验证'}
                </p>
                {t.last_error && <p className="extras pb-caption" style={{ color: 'var(--pb-err, #c04a3a)' }}>上次出错：{t.last_error}</p>}
                <div className="acts">
                  <button
                    type="button"
                    className="pb-btn pb-btn-outline pb-btn-sm"
                    disabled={testingId !== null}
                    onClick={() => handleTest(t)}
                  >
                    {testingId === t.id ? '测试中…' : '测试'}
                  </button>
                  <button type="button" className="pb-btn pb-btn-quiet pb-btn-sm" onClick={() => startEdit(t)}>
                    编辑
                  </button>
                  <button
                    type="button"
                    className="pb-btn pb-btn-quiet pb-btn-sm"
                    onClick={async () => {
                      try {
                        await updateTarget(t.id, { enabled: !t.enabled })
                        await load()
                      } catch (error: any) {
                        toast.error(error?.msg || '操作失败')
                      }
                    }}
                  >
                    {t.enabled ? '停用' : '启用'}
                  </button>
                  <button type="button" className="pb-btn pb-btn-quiet pb-btn-sm" onClick={() => handleDelete(t)}>
                    删除
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {records.length > 0 && (
        <div className="pb-set-block">
          <div className="pb-set-head">
            <h2 className="pb-title-m">最近推送</h2>
          </div>
          {records.map(r => (
            <div key={r.id} className="push-record">
              <span className="pb-caption">{formatDateTime(r.created_at)}</span>
              <span className="pb-caption" style={{ maxWidth: 240, overflow: 'hidden', textOverflow: 'ellipsis' }}>
                {r.document_id}
              </span>
              <span className={r.status === 'ok' ? 'pb-ok' : 'pb-err'}>
                {r.status === 'ok' ? '成功' : `失败：${r.error || ''}`}
              </span>
            </div>
          ))}
        </div>
      )}

      {/* 新建 / 编辑弹窗 */}
      {draft && (
        <div className="pb-modal-scrim" role="dialog" aria-modal="true" aria-label="编辑推送目标">
          <div className="pb-modal" onClick={e => e.stopPropagation()}>
            <div className="pb-modal-head">
              <h2>{draft.id ? '编辑推送目标' : `新增${TYPE_META[draft.type].label}`}</h2>
              <button type="button" className="pb-btn pb-btn-quiet pb-btn-sm" onClick={() => openDraft(null)}>
                取消
              </button>
            </div>
            <div className="pb-modal-body">
              {!draft.id && (
                <div className="field">
                  <label>类型</label>
                  <div className="choice-grid two">
                    {(Object.keys(TYPE_META) as PushTargetType[]).map(type => (
                      <button
                        key={type}
                        type="button"
                        className="choice"
                        aria-pressed={draft.type === type}
                        onClick={() => openDraft(emptyDraft(type))}
                      >
                        <div className="k">
                          {TYPE_META[type].label}
                          {TYPE_META[type].badge && (
                            <span className="preset-tag" style={{ marginLeft: 6 }}>
                              {TYPE_META[type].badge}
                            </span>
                          )}
                        </div>
                        <div className="d">{TYPE_META[type].desc}</div>
                      </button>
                    ))}
                  </div>
                </div>
              )}
              <div className="field">
                <label htmlFor="push-name">名称（自己好认就行）</label>
                <input
                  id="push-name"
                  value={draft.name}
                  maxLength={30}
                  onChange={e => setDraft({ ...draft, name: e.target.value })}
                  placeholder={draft.type === 'feishu_bot' ? '如：我的飞书群' : '如：我的飞书'}
                />
              </div>
              {draft.type === 'feishu' && (
                <div className="field">
                  <label htmlFor="push-smart-paste">快捷粘贴（推荐：整段复制，自动识别）</label>
                  <textarea
                    id="push-smart-paste"
                    rows={2}
                    value={smartText}
                    autoComplete="off"
                    placeholder="把开放平台「凭证与基础信息」页上的 App ID 和 App Secret 一起复制，粘贴到这里；有文件夹链接也可以一起粘"
                    onChange={e => handleSmartPaste(e.target.value)}
                  />
                  {smartHint && <p className="pb-caption">{smartHint}</p>}
                </div>
              )}
              {FIELDS[draft.type].map(f => (
                <div className="field" key={f.key}>
                  <label htmlFor={`push-${f.key}`}>{f.label}</label>
                  <input
                    id={`push-${f.key}`}
                    type={f.secret ? 'password' : 'text'}
                    value={draft.values[f.key] || ''}
                    autoComplete="off"
                    placeholder={
                      f.secret && draft.id !== null ? '留空 = 不修改凭据' : f.placeholder
                    }
                    onChange={e => setDraft({ ...draft, values: { ...draft.values, [f.key]: e.target.value } })}
                  />
                  {f.key === 'folder_token' && (
                    <p className="pb-caption">没填也能推，但文档会落在应用空间（在飞书里不好找）；建议粘贴目标文件夹的整条链接。</p>
                  )}
                </div>
              ))}
              {draft.type === 'feishu_bot' && (
                <p className="pb-caption">
                  30 秒接入：飞书群 → 右上角 ··· → 群机器人 → 添加机器人 → 自定义机器人 → 复制 Webhook 地址粘贴到上面。
                  若机器人设了安全规则：把「书童」加进自定义关键词，并关闭签名校验。
                </p>
              )}
              {draft.type === 'notion' && (
                <p className="pb-caption">
                  需要先在 Notion 里建一个 Integration（ntn_ 开头的 token），并把目标数据库/页面「Connect」给这个 Integration，否则会报权限错误。
                </p>
              )}
              {draft.type === 'flomo' && (
                <p className="pb-caption">
                  Flomo Pro 才有「API 写入」入口：Flomo 扩展插件 → API → 复制 Webhook 链接。只送标题与要点，超 2000 字自动截断。
                </p>
              )}
            </div>
            <div className="pb-modal-foot">
              <button type="button" className="pb-btn pb-btn-quiet pb-btn-sm" onClick={() => openDraft(null)}>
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

export default PushPage
