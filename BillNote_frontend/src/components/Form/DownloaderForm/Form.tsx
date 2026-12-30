// 下载器 Cookie 设置表单：JSON 智能导入优先 → 插件同步 → 手抄兜底。
// 不再回填 Cookie 明文：只从后端读元数据，输入区仅用于写入新值。
import { useCallback, useEffect, useMemo, useState } from 'react'
import { useParams } from 'react-router-dom'
import toast from 'react-hot-toast'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import {
  getDownloaderCookieMeta,
  updateDownloaderCookie,
  type DownloaderCookieMeta,
} from '@/services/downloader'
import { platformInfo } from '@/constant/note.ts'
import { COOKIE_RULES, COOKIE_PLATFORMS } from '@/lib/cookieWhitelist'
import {
  looksLikeCookieJson,
  parseCookieJson,
  pairsToCookieString,
  summarizeCookieImport,
} from '@/lib/cookieImport'
import {
  AlertTriangle,
  CheckCircle2,
  Eraser,
  FileJson,
  HelpCircle,
  Loader2,
  RefreshCw,
  Save,
  Upload,
  XCircle,
} from 'lucide-react'

type CookieGuide = {
  steps: string[]
  privacy: string
}

const COOKIE_GUIDES: Record<string, CookieGuide> = {
  bilibili: {
    steps: [
      '在浏览器里登录 bilibili.com（登录后随便打开一个视频页）。',
      '装 Cookie-Editor 后点 Export → JSON，把整段粘到上面的导入框即可，不用自己找字段。',
      '手抄兜底：按 F12 → Application → Cookies，复制 SESSDATA（必填）、bili_jct、DedeUserID。',
      '按 `SESSDATA=xxx; bili_jct=yyy; DedeUserID=zzz` 的格式粘贴保存。',
    ],
    privacy: 'SESSDATA 等同于你的登录凭证，只保存在本机后端配置里，不要截图或发给他人；公共电脑用完请点「删除已保存的 Cookie」。',
  },
  youtube: {
    steps: [
      '建议用无痕窗口打开 youtube.com 并登录（避免污染主账号 Cookie）。',
      '装 Cookie-Editor 后点 Export → JSON，整段粘到导入框，软件会自动挑出必要字段。',
      '手抄兜底：按 F12 → Application → Cookies，复制 SID、HSID、SSID、APISID、SAPISID。',
      '公开视频通常不需要 Cookie；只有会员 / 年龄限制 / 需登录的内容才填。',
    ],
    privacy: 'YouTube Cookie 泄露等于账号被登录，建议使用小号，且不要在多台设备间同步这段文本。',
  },
  douyin: {
    steps: [
      '浏览器打开 douyin.com 并登录。',
      '装 Cookie-Editor 后点 Export → JSON，整段粘到导入框。',
      '手抄兜底：按 F12 → Application → Cookies，复制 sessionid、ttwid、msToken。',
      '抖音风控较严、Cookie 有效期短，失败时回来重新导出一次。',
    ],
    privacy: 'Cookie 包含你的登录态与设备标识，只在本机使用；不要分享给第三方工具。',
  },
  kuaishou: {
    steps: [
      '浏览器打开 kuaishou.com 并登录。',
      '装 Cookie-Editor 后点 Export → JSON，整段粘到导入框。',
      '手抄兜底：按 F12 → Application → Cookies，复制 did、kuaishou.server.web_st、userId。',
      '拼成 `name=value; name=value` 粘贴保存也可以。',
    ],
    privacy: 'Cookie 属于账号凭证，注意不要外泄；用完可在本页点「删除已保存的 Cookie」。',
  },
  xiaohongshu: {
    steps: [
      '浏览器打开 xiaohongshu.com 并登录（建议用小号）。',
      '装 Cookie-Editor 后点 Export → JSON，整段粘到导入框，自动识别 web_session、a1。',
      '或者装 Pageboy 浏览器插件，在插件「下载配置」页点「从浏览器同步」（免导出）。',
      '保存后重试任务；提示登录失效时回到本页重新导入或同步。',
    ],
    privacy: '自动化访问可能触发平台风控，请使用小号并控制频率；Cookie 只写入本机后端配置。',
  },
}

const formatUpdatedAt = (value: string | null) => {
  if (!value) return ''
  return value.slice(0, 19).replace('T', ' ')
}

const DownloaderForm = () => {
  const { id } = useParams()
  const platform = platformInfo(id)
  const guide = id ? COOKIE_GUIDES[id] : undefined
  const rule = id ? COOKIE_RULES[id] : undefined

  const [meta, setMeta] = useState<DownloaderCookieMeta | null>(null)
  const [input, setInput] = useState('')
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [refreshing, setRefreshing] = useState(false)
  const [guideOpen, setGuideOpen] = useState(false)
  const [syncOpen, setSyncOpen] = useState(false)
  const [dragging, setDragging] = useState(false)

  const loadMeta = useCallback(async () => {
    if (!id) return
    try {
      setMeta(await getDownloaderCookieMeta(id))
    } catch {
      setMeta(null)
    }
  }, [id])

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setInput('')
    loadMeta().finally(() => {
      if (!cancelled) setLoading(false)
    })
    return () => {
      cancelled = true
    }
  }, [loadMeta])

  // 没配过 Cookie 时默认展开获取教程，配过就折叠
  useEffect(() => {
    if (!loading) setGuideOpen(!meta?.configured)
  }, [loading, id])

  const isJson = looksLikeCookieJson(input)
  const importResult = useMemo(
    () => (isJson ? parseCookieJson(input) : null),
    [input, isJson],
  )
  const importablePlatforms = useMemo(
    () =>
      importResult
        ? COOKIE_PLATFORMS.filter(
            p =>
              importResult.byPlatform[p].matchedCount > 0 &&
              importResult.byPlatform[p].missingRequired.length === 0,
          )
        : [],
    [importResult],
  )

  const saveManual = async () => {
    const value = input.trim()
    if (value && value.length < 10) {
      toast.error('Cookie 内容太短，请确认复制完整')
      return
    }
    setSaving(true)
    try {
      await updateDownloaderCookie({ platform: id, cookie: value })
      setInput('')
      await loadMeta()
      toast.success(value ? '保存成功' : '已清空该平台的 Cookie')
    } catch {
      toast.error('保存失败')
    } finally {
      setSaving(false)
    }
  }

  const importPlatforms = async (platforms: string[]) => {
    if (!importResult || platforms.length === 0) return
    setSaving(true)
    try {
      for (const p of platforms) {
        await updateDownloaderCookie({
          platform: p,
          cookie: pairsToCookieString(importResult.byPlatform[p].pairs),
        })
      }
      setInput('')
      await loadMeta()
      toast.success(`已导入 ${platforms.map(p => COOKIE_RULES[p].label).join('、')} 的 Cookie`)
    } catch {
      toast.error('导入失败，请检查后端是否在线')
    } finally {
      setSaving(false)
    }
  }

  const refreshFromBackend = async () => {
    setRefreshing(true)
    try {
      await loadMeta()
      toast.success('已刷新后端 Cookie 状态')
    } finally {
      setRefreshing(false)
    }
  }

  const handleFile = async (file?: File) => {
    if (!file) return
    try {
      setInput(await file.text())
      toast.success(`已读取 ${file.name}，点「识别并导入」即可`)
    } catch {
      toast.error('读取文件失败')
    }
  }

  if (!id) {
    return (
      <div className="text-muted-foreground p-4 text-sm">
        从左侧选择一个平台，查看并填写它的 Cookie。
      </div>
    )
  }

  if (loading) {
    return (
      <div className="flex items-center gap-2 p-4 text-muted-foreground">
        <Loader2 className="h-4 w-4 animate-spin" />
        加载中…
      </div>
    )
  }

  const configured = Boolean(meta?.configured)

  return (
    <div className="max-w-2xl p-4">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-lg font-bold">设置{platform?.label}下载器 Cookie</h2>
        {configured ? (
          <span className="inline-flex items-center gap-1 rounded bg-green-500/10 px-2 py-0.5 text-xs text-green-600">
            <CheckCircle2 className="h-3 w-3" />
            已配置（{meta?.entry_count ?? 0} 项）
          </span>
        ) : (
          <span className="text-muted-foreground inline-flex items-center gap-1 rounded bg-muted px-2 py-0.5 text-xs">
            <XCircle className="h-3 w-3" />
            未配置
          </span>
        )}
      </div>

      {platform?.cookie === false ? (
        <p className="text-muted-foreground mt-2 text-sm">
          「{platform?.label}」无需 Cookie，可直接生成笔记。
        </p>
      ) : (
        <>
          <p className="text-muted-foreground mt-2 text-sm">
            Cookie 只写入本机后端配置，页面上不回显明文。
            {configured ? ' 需要更新时，粘贴新导出的 JSON 或手工值即可覆盖。' : ' 推荐直接粘贴 Cookie-Editor 导出的 JSON。'}
          </p>

          {configured && (
            <div className="mt-3 rounded-md border border-border px-3 py-2 text-xs">
              <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
                <span>关键字段：{rule?.required.length ? `需 ${rule.required.join('、')}` : '无强制要求'}</span>
                <span>
                  {meta?.missing_required?.length ? (
                    <span className="inline-flex items-center gap-1 text-amber-700 dark:text-amber-300">
                      <AlertTriangle className="h-3 w-3" />
                      缺 {meta.missing_required.join('、')}，请重新登录并导入
                    </span>
                  ) : (
                    <span className="text-green-600">关键字段齐全</span>
                  )}
                </span>
                {meta?.updated_at && (
                  <span className="text-muted-foreground">更新于 {formatUpdatedAt(meta.updated_at)}</span>
                )}
              </div>
            </div>
          )}

          {/* 折叠教程：手抄兜底步骤与隐私提示 */}
          {guide && (
            <details
              open={guideOpen}
              onToggle={e => setGuideOpen((e.target as HTMLDetailsElement).open)}
              className="mt-3 rounded-md border border-border"
            >
              <summary className="flex cursor-pointer list-none items-center gap-2 px-3 py-2 text-sm font-medium">
                <HelpCircle className="h-4 w-4" />
                怎么获取 Cookie（JSON 导入 / 插件同步 / 手抄）
                <span className="text-muted-foreground ml-auto text-xs">{guideOpen ? '收起' : '展开'}</span>
              </summary>
              <div className="border-t border-border px-3 py-2">
                <ol className="text-muted-foreground list-decimal space-y-1 pl-5 text-sm leading-relaxed">
                  {guide.steps.map(step => (
                    <li key={step}>{step}</li>
                  ))}
                </ol>
                <p className="mt-2 rounded bg-amber-500/10 px-2 py-1.5 text-xs leading-relaxed text-amber-700 dark:text-amber-300">
                  隐私提示：{guide.privacy}
                </p>
              </div>
            </details>
          )}

          {/* 全平台插件同步入口 */}
          <div className="mt-3 rounded-md border border-border">
            <button
              type="button"
              className="flex w-full items-center gap-2 px-3 py-2 text-left text-sm font-medium"
              onClick={() => setSyncOpen(v => !v)}
            >
              <RefreshCw className="h-4 w-4" />
              用 Pageboy 浏览器插件一键同步（免导出）
              <span className="text-muted-foreground ml-auto text-xs">{syncOpen ? '收起' : '展开'}</span>
            </button>
            {syncOpen && (
              <div className="border-t border-border px-3 py-2 text-sm">
                <ol className="text-muted-foreground list-decimal space-y-1 pl-5 leading-relaxed">
                  <li>在登录目标站的那个浏览器里安装 Pageboy 插件（BillNote_extension）。</li>
                  <li>在浏览器里登录 {platform?.label}，再打开插件的「下载配置」页。</li>
                  <li>点「{platform?.label}」行的「从浏览器同步」，或点「全部同步」一次刷新 5 个平台。</li>
                </ol>
                <div className="mt-2 flex flex-wrap items-center gap-2">
                  <Button size="sm" variant="outline" disabled={refreshing} onClick={refreshFromBackend}>
                    {refreshing ? (
                      <Loader2 className="mr-1 h-4 w-4 animate-spin" />
                    ) : (
                      <RefreshCw className="mr-1 h-4 w-4" />
                    )}
                    已完成同步，刷新
                  </Button>
                  <span className="text-muted-foreground text-xs">
                    同步只传必要字段并覆盖后端配置；也可继续用上面的 JSON 导入。
                  </span>
                </div>
              </div>
            )}
          </div>

          {/* 输入区：自动识别 JSON / 手工文本，支持拖入 .json 文件 */}
          <div
            className={`mt-3 flex flex-col gap-2 rounded-md ${dragging ? 'border-2 border-dashed border-ink bg-muted/60 p-2' : ''}`}
            onDragOver={e => {
              e.preventDefault()
              setDragging(true)
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={e => {
              e.preventDefault()
              setDragging(false)
              void handleFile(e.dataTransfer.files?.[0])
            }}
          >
            <div className="flex flex-wrap items-center gap-2">
              <label className="text-sm font-medium" htmlFor="downloader-cookie">
                {isJson ? 'Cookie-Editor JSON 智能导入' : 'Cookie 输入（支持 JSON 或手工拼接）'}
              </label>
              <span className="text-muted-foreground inline-flex items-center gap-1 text-xs">
                <FileJson className="h-3 w-3" />
                可拖入 .json 文件
              </span>
            </div>
            <Textarea
              id="downloader-cookie"
              value={input}
              onChange={e => setInput(e.target.value)}
              placeholder={
                '打开 Cookie-Editor → 在当前站点点 Export（JSON）→ 把整段粘到这儿；\n也可以按 name=value; name=value 手工填写'
              }
              className="min-h-[140px] font-mono text-xs break-all"
              spellCheck={false}
            />
            <p className="text-muted-foreground text-xs">
              {isJson
                ? '已识别为 JSON：只在本机解析，自动按域名分平台、挑必要字段，不会上传第三方。'
                : `支持整段 JSON 或手工拼接；当前 ${input.trim().length} 字符。`}
            </p>
          </div>

          {/* JSON 识别预览 */}
          {importResult && (
            <div className="mt-3 rounded-md border border-border px-3 py-2 text-sm">
              <div className="flex items-center gap-2 font-medium">
                <FileJson className="h-4 w-4" />
                {importResult.error || summarizeCookieImport(importResult)}
              </div>
              {!importResult.error && (
                <>
                  <ul className="text-muted-foreground mt-2 space-y-1 text-xs">
                    {COOKIE_PLATFORMS.filter(
                      p => importResult.byPlatform[p].matchedCount > 0 || importResult.byPlatform[p].missingRequired.length > 0,
                    ).map(p => {
                      const row = importResult.byPlatform[p]
                      return (
                        <li key={p} className="flex flex-wrap items-center gap-2">
                          <span>{COOKIE_RULES[p].label}：命中 {row.matchedCount} 项</span>
                          {row.missingRequired.length > 0 && (
                            <span className="inline-flex items-center gap-1 text-amber-700 dark:text-amber-300">
                              <AlertTriangle className="h-3 w-3" />
                              缺 {row.missingRequired.join('、')}，请先在浏览器登录 {COOKIE_RULES[p].domains[0]} 后重新导出（该平台将被跳过）
                            </span>
                          )}
                        </li>
                      )
                    })}
                  </ul>
                  {importablePlatforms.length > 0 && (
                    <div className="mt-3 flex flex-wrap gap-2">
                      <Button
                        size="sm"
                        disabled={saving}
                        onClick={() => void importPlatforms(importablePlatforms)}
                      >
                        <Upload className="mr-1 h-4 w-4" />
                        识别并导入{importablePlatforms.length > 1 ? `全部 ${importablePlatforms.length} 个平台` : `到${COOKIE_RULES[importablePlatforms[0]].label}`}
                      </Button>
                      {importablePlatforms.length > 1 && importablePlatforms.includes(id) && (
                        <Button size="sm" variant="outline" disabled={saving} onClick={() => void importPlatforms([id])}>
                          仅导入{platform?.label}
                        </Button>
                      )}
                    </div>
                  )}
                </>
              )}
            </div>
          )}

          <div className="mt-3 flex flex-wrap gap-2">
            {!isJson && (
              <Button onClick={saveManual} disabled={saving}>
                {saving ? (
                  <Loader2 className="mr-1 h-4 w-4 animate-spin" />
                ) : (
                  <Save className="mr-1 h-4 w-4" />
                )}
                保存
              </Button>
            )}
            <Button variant="outline" disabled={saving || !input} onClick={() => setInput('')}>
              <Eraser className="mr-1 h-4 w-4" />
              清空输入
            </Button>
            <Button
              variant="ghost"
              disabled={!configured || saving}
              onClick={async () => {
                setSaving(true)
                try {
                  await updateDownloaderCookie({ platform: id, cookie: '' })
                  await loadMeta()
                  toast.success('已删除该平台的 Cookie')
                } catch {
                  toast.error('删除失败')
                } finally {
                  setSaving(false)
                }
              }}
            >
              删除已保存的 Cookie
            </Button>
          </div>
        </>
      )}
    </div>
  )
}

export default DownloaderForm
