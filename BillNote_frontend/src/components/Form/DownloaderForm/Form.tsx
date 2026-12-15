// 下载器 Cookie 设置表单
import { useCallback, useEffect, useState } from 'react'
import { useParams } from 'react-router-dom'
import toast from 'react-hot-toast'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import { getDownloaderCookie, updateDownloaderCookie } from '@/services/downloader'
import { platformInfo } from '@/constant/note.ts'
import { CheckCircle2, Eraser, HelpCircle, Loader2, RefreshCw, Save, XCircle } from 'lucide-react'

// 每个平台的「如何获取 Cookie」教程：3-5 步 + 隐私提示。
// 以前只有一行输入框，用户既不知道要复制哪些字段，也没法核对内容。
type CookieGuide = {
  steps: string[]
  privacy: string
  /** 是否有「从浏览器插件同步」通道 */
  extensionSync?: boolean
}

const COOKIE_GUIDES: Record<string, CookieGuide> = {
  bilibili: {
    steps: [
      '在浏览器里登录 bilibili.com（登录后随便打开一个视频页）。',
      '按 F12 打开开发者工具 →「Application / 应用」→ 左侧「Cookies」→ 选中 https://www.bilibili.com。',
      '找到 SESSDATA（必填）、bili_jct、DedeUserID 三行，双击 Value 复制。',
      '按 `SESSDATA=xxx; bili_jct=yyy; DedeUserID=zzz` 的格式粘贴到下面的输入框并保存。',
    ],
    privacy: 'SESSDATA 等同于你的登录凭证，只保存在本机后端配置里，不要截图或发给他人；公共电脑用完请点「清除」。',
  },
  youtube: {
    steps: [
      '建议用无痕窗口打开 youtube.com 并登录（避免污染主账号 Cookie）。',
      '按 F12 →「Application / 应用」→「Cookies」→ https://www.youtube.com。',
      '复制 SID、HSID、SSID、APISID、SAPISID（或整段 Cookie 直接全选复制）。',
      '公开视频通常不需要 Cookie；只有会员 / 年龄限制 / 需登录的内容才填。',
    ],
    privacy: 'YouTube Cookie 泄露等于账号被登录，建议使用小号，且不要在多台设备间同步这段文本。',
  },
  douyin: {
    steps: [
      '浏览器打开 douyin.com 并登录。',
      '按 F12 →「Application / 应用」→「Cookies」→ https://www.douyin.com。',
      '至少复制 sessionid、ttwid、msToken 这几项，拼成 `name=value; name=value` 的形式。',
      '抖音风控较严、Cookie 有效期短，失败时回来重新复制一次。',
    ],
    privacy: 'Cookie 包含你的登录态与设备标识，只在本机使用；不要分享给第三方工具。',
  },
  kuaishou: {
    steps: [
      '浏览器打开 kuaishou.com 并登录。',
      '按 F12 →「Application / 应用」→「Cookies」→ https://www.kuaishou.com。',
      '复制 did、kuaishou.server.web_st、userId 等关键项。',
      '拼成 `name=value; name=value` 粘贴保存。',
    ],
    privacy: 'Cookie 属于账号凭证，注意不要外泄；用完可在本页点「清除」。',
  },
  xiaohongshu: {
    steps: [
      '浏览器打开 xiaohongshu.com 并登录（建议用小号）。',
      '按 F12 →「Application / 应用」→「Cookies」→ https://www.xiaohongshu.com，至少复制 web_session、a1。',
      '或者安装 BiliNote 浏览器插件，在插件「下载配置」页点「从浏览器同步」（推荐，免手抄）。',
      '保存后重试任务；提示登录失效时回到本页更新 Cookie。',
    ],
    privacy: '自动化访问可能触发平台风控，请使用小号并控制频率；Cookie 只写入本机后端配置。',
    extensionSync: true,
  },
}

const DownloaderForm = () => {
  const { id } = useParams()
  const platform = platformInfo(id)
  const guide = id ? COOKIE_GUIDES[id] : undefined

  const [cookie, setCookie] = useState('')
  const [savedCookie, setSavedCookie] = useState('')
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [refreshing, setRefreshing] = useState(false)
  const [guideOpen, setGuideOpen] = useState(false)
  const [syncOpen, setSyncOpen] = useState(false)

  const loadCookie = useCallback(async () => {
    if (!id) return
    try {
      const res = await getDownloaderCookie(id)
      const value = res?.cookie || ''
      setCookie(value)
      setSavedCookie(value)
    } catch {
      setCookie('')
      setSavedCookie('')
    }
  }, [id])

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    loadCookie().finally(() => {
      if (!cancelled) setLoading(false)
    })
    return () => {
      cancelled = true
    }
  }, [loadCookie])

  // 没配过 Cookie 时默认展开教程，配过就折叠，避免每次都占满屏幕
  useEffect(() => {
    if (!loading) setGuideOpen(!savedCookie)
  }, [loading, id])

  const onSubmit = async () => {
    const value = cookie.trim()
    if (value && value.length < 10) {
      toast.error('Cookie 内容太短，请确认复制完整')
      return
    }
    setSaving(true)
    try {
      await updateDownloaderCookie({ platform: id, cookie: value })
      setSavedCookie(value)
      toast.success(value ? '保存成功' : '已清空该平台的 Cookie')
    } catch {
      toast.error('保存失败')
    } finally {
      setSaving(false)
    }
  }

  // 插件同步走的是同一个后端接口，这里只重新拉一次后端的最新值
  const refreshFromBackend = async () => {
    setRefreshing(true)
    try {
      await loadCookie()
      toast.success('已刷新后端 Cookie')
    } finally {
      setRefreshing(false)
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

  const configured = savedCookie.length > 0
  const dirty = cookie.trim() !== savedCookie

  return (
    <div className="max-w-2xl p-4">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-lg font-bold">设置{platform?.label}下载器 Cookie</h2>
        {configured ? (
          <span className="inline-flex items-center gap-1 rounded bg-green-500/10 px-2 py-0.5 text-xs text-green-600">
            <CheckCircle2 className="h-3 w-3" />
            已配置（{savedCookie.length} 字符）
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
            Cookie 只写入本机后端配置，用于下载需要登录态的内容。
            {configured ? ' 修改后点「保存」生效。' : ' 还没配置时，先看下面的教程再粘贴。'}
          </p>

          {/* 折叠教程：3-5 步 + 隐私提示 */}
          {guide && (
            <details
              open={guideOpen}
              onToggle={e => setGuideOpen((e.target as HTMLDetailsElement).open)}
              className="mt-3 rounded-md border border-border"
            >
              <summary className="flex cursor-pointer list-none items-center gap-2 px-3 py-2 text-sm font-medium">
                <HelpCircle className="h-4 w-4" />
                如何获取 Cookie（{guide.steps.length} 步）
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

          {/* 小红书：插件同步入口 */}
          {guide?.extensionSync && (
            <div className="mt-3 rounded-md border border-border">
              <button
                type="button"
                className="flex w-full items-center gap-2 px-3 py-2 text-left text-sm font-medium"
                onClick={() => setSyncOpen(v => !v)}
              >
                <RefreshCw className="h-4 w-4" />
                从浏览器插件同步
                <span className="text-muted-foreground ml-auto text-xs">{syncOpen ? '收起' : '展开'}</span>
              </button>
              {syncOpen && (
                <div className="border-t border-border px-3 py-2 text-sm">
                  <ol className="text-muted-foreground list-decimal space-y-1 pl-5 leading-relaxed">
                    <li>安装 BiliNote 浏览器插件（BillNote_extension）。</li>
                    <li>在浏览器里登录小红书，再打开插件的「下载配置」页。</li>
                    <li>在小红书一行点「从浏览器同步」，插件会把 Cookie 写入本机后端。</li>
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
                      同步会覆盖本页内容，插件与本页读写的是同一份后端配置。
                    </span>
                  </div>
                </div>
              )}
            </div>
          )}

          <div className="mt-3 flex flex-col gap-2">
            <label className="text-sm font-medium" htmlFor="downloader-cookie">
              Cookie
            </label>
            <Textarea
              id="downloader-cookie"
              value={cookie}
              onChange={e => setCookie(e.target.value)}
              placeholder={
                id === 'xiaohongshu'
                  ? '粘贴整段 Cookie（需包含 web_session、a1）'
                  : '粘贴整段 Cookie，格式：name=value; name=value'
              }
              className="min-h-[140px] font-mono text-xs break-all"
              spellCheck={false}
            />
            <p className="text-muted-foreground text-xs">
              支持多行粘贴；保存时会去掉首尾空白。当前 {cookie.trim().length} 字符
              {dirty ? '，有未保存的修改' : ''}。
            </p>
          </div>

          <div className="mt-3 flex flex-wrap gap-2">
            <Button onClick={onSubmit} disabled={saving}>
              {saving ? (
                <Loader2 className="mr-1 h-4 w-4 animate-spin" />
              ) : (
                <Save className="mr-1 h-4 w-4" />
              )}
              保存
            </Button>
            <Button
              variant="outline"
              disabled={saving || (!cookie && !configured)}
              onClick={() => setCookie('')}
            >
              <Eraser className="mr-1 h-4 w-4" />
              清空输入
            </Button>
            <Button
              variant="ghost"
              disabled={!configured || saving}
              onClick={async () => {
                setCookie('')
                setSaving(true)
                try {
                  await updateDownloaderCookie({ platform: id, cookie: '' })
                  setSavedCookie('')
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
