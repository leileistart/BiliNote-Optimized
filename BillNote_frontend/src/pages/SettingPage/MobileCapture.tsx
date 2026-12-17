import { useCallback, useEffect, useMemo, useState } from 'react'
import qrcode from 'qrcode-generator'
import toast from 'react-hot-toast'
import {
  AlertTriangle,
  Check,
  Copy,
  Loader2,
  QrCode,
  RefreshCw,
  Smartphone,
  Wifi,
  XCircle,
} from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@/components/ui/card'
import { ScrollArea } from '@/components/ui/scroll-area'
import { Switch } from '@/components/ui/switch'
import {
  getCaptureInfo,
  generateCaptureToken,
  revokeCaptureToken,
  setCaptureEnabled,
  type CaptureAddress,
  type CaptureInfo,
  type CaptureRecentItem,
} from '@/services/capture'

const STATUS_STYLE: Record<string, string> = {
  SUCCESS: 'bg-emerald-100 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300',
  FAILED: 'bg-red-100 text-red-700 dark:bg-red-500/15 dark:text-red-300',
  CANCELLED: 'bg-gray-200 text-gray-700 dark:bg-gray-500/20 dark:text-gray-300',
  INTERRUPTED: 'bg-amber-100 text-amber-700 dark:bg-amber-500/15 dark:text-amber-300',
}

/** 纯本地生成二维码 SVG：不请求任何外网服务，链接里带 #t= 也不会上传到服务端 */
function qrSvg(value: string): string {
  const qr = qrcode(0, 'M')
  qr.addData(value)
  qr.make()
  return qr.createSvgTag({ cellSize: 6, margin: 2, scalable: true })
}

function statusClass(status: string): string {
  return STATUS_STYLE[status] || 'bg-blue-100 text-blue-700 dark:bg-blue-500/15 dark:text-blue-300'
}

function formatTime(value?: string | null): string {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString('zh-CN', { hour12: false })
}

export default function MobileCapturePage() {
  const [info, setInfo] = useState<CaptureInfo | null>(null)
  const [loading, setLoading] = useState(true)
  const [refreshing, setRefreshing] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [selectedIp, setSelectedIp] = useState<string>('')
  const [plainToken, setPlainToken] = useState<string>('')
  const [busy, setBusy] = useState<'toggle' | 'token' | 'revoke' | null>(null)
  const [confirmRotate, setConfirmRotate] = useState(false)
  const [confirmRevoke, setConfirmRevoke] = useState(false)

  const load = useCallback(async (refresh = false) => {
    try {
      setError(null)
      const data = await getCaptureInfo(refresh)
      setInfo(data)
      setSelectedIp(prev => {
        if (prev && data.server.addresses.some(item => item.ip === prev)) return prev
        const reachable = data.server.addresses.find(item => item.reachable)
        return reachable?.ip || data.server.addresses[0]?.ip || ''
      })
    } catch (e: any) {
      setError(e?.msg || '无法读取手机投递配置，请确认后端已启动')
    } finally {
      setLoading(false)
      setRefreshing(false)
    }
  }, [])

  useEffect(() => {
    load()
  }, [load])

  // 最近投递会随电脑端任务推进而变化，10 秒自动刷新一次
  useEffect(() => {
    const timer = window.setInterval(() => load(), 10000)
    return () => window.clearInterval(timer)
  }, [load])

  const addresses: CaptureAddress[] = info?.server.addresses || []
  const selected = addresses.find(item => item.ip === selectedIp) || addresses[0]
  const pageUrl = selected?.url || info?.server.primary_url || ''
  const qrValue = plainToken ? `${pageUrl}#t=${plainToken}` : pageUrl
  const qrMarkup = useMemo(() => (qrValue ? qrSvg(qrValue) : ''), [qrValue])
  const token = info?.token
  const hasToken = Boolean(token?.exists)
  const loopbackOnly = Boolean(info?.server.loopback_only)
  const noAddress = addresses.length === 0

  const copy = async (text: string, label: string) => {
    if (!text) return
    try {
      await navigator.clipboard.writeText(text)
      toast.success(`${label}已复制`)
    } catch {
      toast.error('复制失败，请手动选中后复制')
    }
  }

  const handleToggle = async (next: boolean) => {
    setBusy('toggle')
    try {
      await setCaptureEnabled(next)
      toast.success(next ? '手机投递已开启' : '手机投递已关闭')
      await load()
    } catch (e: any) {
      toast.error(e?.msg || '切换开关失败')
    } finally {
      setBusy(null)
    }
  }

  const handleGenerate = async () => {
    setBusy('token')
    try {
      const created = await generateCaptureToken()
      setPlainToken(created.token)
      setConfirmRotate(false)
      toast.success('令牌已生成，请立即复制或扫码')
      await load(true)
    } catch (e: any) {
      toast.error(e?.msg || '生成令牌失败')
    } finally {
      setBusy(null)
    }
  }

  const handleRevoke = async () => {
    setBusy('revoke')
    try {
      await revokeCaptureToken()
      setPlainToken('')
      setConfirmRevoke(false)
      toast.success('令牌已作废，手机端将无法继续投递')
      await load()
    } catch (e: any) {
      toast.error(e?.msg || '作废令牌失败')
    } finally {
      setBusy(null)
    }
  }

  return (
    <ScrollArea className="h-full overflow-y-auto bg-background">
      <div className="container mx-auto max-w-3xl px-4 py-8">
        <div className="mb-6 flex items-start gap-3">
          <div className="bg-primary/10 text-primary flex h-10 w-10 items-center justify-center rounded-xl">
            <Smartphone className="h-5 w-5" />
          </div>
          <div>
            <h1 className="text-2xl font-semibold">手机投递</h1>
            <p className="text-muted-foreground text-sm">
              手机扫码贴链接，电脑自动开始生成笔记。只在局域网内可用，不对外网开放。
            </p>
          </div>
        </div>

        {error && (
          <div className="mb-4 flex items-start gap-2 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700 dark:border-red-500/30 dark:bg-red-500/10 dark:text-red-300">
            <XCircle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        <Card className="mb-4">
          <CardHeader className="flex flex-row items-start justify-between gap-4">
            <div>
              <CardTitle className="flex items-center gap-2 text-base">
                <Wifi className="h-4 w-4" />
                投递开关
              </CardTitle>
              <CardDescription>
                关闭后手机无法投递，电脑端仍可正常使用。
              </CardDescription>
            </div>
            <div className="flex items-center gap-2">
              {busy === 'toggle' && <Loader2 className="text-muted-foreground h-4 w-4 animate-spin" />}
              <Switch
                checked={Boolean(info?.enabled)}
                disabled={loading || busy === 'toggle'}
                onCheckedChange={handleToggle}
              />
            </div>
          </CardHeader>
          <CardContent className="space-y-4">
            <div>
              <div className="mb-2 flex items-center justify-between">
                <div className="text-sm font-medium">局域网地址</div>
                <Button
                  variant="ghost"
                  size="sm"
                  disabled={refreshing}
                  onClick={() => {
                    setRefreshing(true)
                    load(true)
                  }}
                >
                  <RefreshCw className={refreshing ? 'h-4 w-4 animate-spin' : 'h-4 w-4'} />
                  刷新
                </Button>
              </div>

              {noAddress ? (
                <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-800 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-200">
                  没有探测到局域网 IP：请确认电脑已连接 Wi-Fi 或网线，然后点「刷新」。
                </div>
              ) : (
                <div className="space-y-2">
                  {addresses.map(item => (
                    <button
                      key={item.ip}
                      type="button"
                      onClick={() => setSelectedIp(item.ip)}
                      className={`flex w-full items-center justify-between rounded-lg border px-3 py-2 text-left text-sm transition ${
                        item.ip === selected?.ip
                          ? 'border-primary bg-primary/5'
                          : 'border-border hover:bg-accent/50'
                      }`}
                    >
                      <span className="flex items-center gap-2">
                        {item.ip === selected?.ip ? (
                          <Check className="text-primary h-4 w-4" />
                        ) : (
                          <span className="h-4 w-4" />
                        )}
                        <span className="font-mono">{item.url}</span>
                        {item.preferred && (
                          <Badge variant="secondary" className="ml-1">
                            默认
                          </Badge>
                        )}
                      </span>
                      <Badge variant={item.reachable ? 'default' : 'outline'}>
                        {item.reachable ? '可访问' : '连不上'}
                      </Badge>
                    </button>
                  ))}
                </div>
              )}

              {loopbackOnly && (
                <div className="mt-3 flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-800 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-200">
                  <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
                  <span>
                    服务只在 127.0.0.1 上监听，手机连不上。请用
                    <code className="mx-1 rounded bg-black/5 px-1">BACKEND_HOST=0.0.0.0</code>
                    重启后端（默认值就是 0.0.0.0），或检查启动命令里的 --host 参数。
                  </span>
                </div>
              )}
            </div>
          </CardContent>
        </Card>

        <Card className="mb-4">
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-base">
              <QrCode className="h-4 w-4" />
              扫码投递
            </CardTitle>
            <CardDescription>
              {plainToken
                ? '这个二维码已经带上令牌，扫码后直接贴链接即可。'
                : '扫码打开投递页；页面上首次需要粘贴一次令牌（生成令牌后这里会给出免输入的二维码）。'}
            </CardDescription>
          </CardHeader>
          <CardContent>
            <div className="flex flex-col gap-5 sm:flex-row">
              <div className="bg-white mx-auto w-44 shrink-0 rounded-xl border p-2 sm:mx-0 [&_svg]:h-auto [&_svg]:w-full">
                {qrMarkup ? (
                  <div dangerouslySetInnerHTML={{ __html: qrMarkup }} />
                ) : (
                  <div className="text-muted-foreground flex h-40 items-center justify-center text-xs">
                    暂无可用地址
                  </div>
                )}
              </div>
              <div className="min-w-0 flex-1 space-y-3">
                <div>
                  <div className="text-muted-foreground mb-1 text-xs">手机打开的地址</div>
                  <div className="flex items-center gap-2">
                    <code className="min-w-0 flex-1 truncate rounded-md bg-muted px-2 py-1.5 text-xs">
                      {pageUrl || '暂无可用地址'}
                    </code>
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={!pageUrl}
                      onClick={() => copy(pageUrl, '投递页链接')}
                    >
                      <Copy className="h-4 w-4" />
                      复制
                    </Button>
                  </div>
                </div>
                {plainToken && (
                  <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 dark:border-emerald-500/30 dark:bg-emerald-500/10">
                    <div className="text-xs font-medium text-emerald-800 dark:text-emerald-200">
                      新令牌（只显示这一次，换页后不再显示）
                    </div>
                    <div className="mt-1 flex items-center gap-2">
                      <code className="min-w-0 flex-1 truncate text-xs text-emerald-900 dark:text-emerald-100">
                        {plainToken}
                      </code>
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => copy(plainToken, '投递令牌')}
                      >
                        <Copy className="h-4 w-4" />
                        复制
                      </Button>
                    </div>
                  </div>
                )}
                <p className="text-muted-foreground text-xs leading-relaxed">
                  手机和电脑必须连同一个 Wi-Fi；电脑端防火墙若拦截了 {info?.server.port || 8483} 端口，手机也会打不开。
                </p>
              </div>
            </div>
          </CardContent>
        </Card>

        <Card className="mb-4">
          <CardHeader>
            <CardTitle className="text-base">投递令牌</CardTitle>
            <CardDescription>
              令牌只在本机数据库里以哈希形式保存，重新生成会立刻作废旧令牌。
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            {loading ? (
              <div className="text-muted-foreground flex items-center gap-2 text-sm">
                <Loader2 className="h-4 w-4 animate-spin" /> 读取中…
              </div>
            ) : hasToken ? (
              <div className="text-sm">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge variant={token?.expired ? 'destructive' : 'secondary'}>
                    {token?.expired ? '已过期' : '已启用'}
                  </Badge>
                  <code className="rounded bg-muted px-1.5 py-0.5 text-xs">{token?.token_hint}</code>
                  <span className="text-muted-foreground text-xs">
                    创建 {formatTime(token?.created_at)}
                  </span>
                </div>
                <div className="text-muted-foreground mt-1 text-xs">
                  最近使用：{formatTime(token?.last_used_at)} · 到期：
                  {token?.expires_at ? formatTime(token.expires_at) : '长期有效'}
                </div>
              </div>
            ) : (
              <div className="text-sm text-muted-foreground">
                还没有令牌。生成后请立刻扫码或复制，页面刷新后不会再显示明文。
              </div>
            )}

            <div className="flex flex-wrap gap-2">
              {hasToken ? (
                confirmRotate ? (
                  <>
                    <Button variant="destructive" size="sm" disabled={busy === 'token'} onClick={handleGenerate}>
                      {busy === 'token' && <Loader2 className="h-4 w-4 animate-spin" />}
                      确认轮换
                    </Button>
                    <Button variant="ghost" size="sm" onClick={() => setConfirmRotate(false)}>
                      取消
                    </Button>
                  </>
                ) : (
                  <Button variant="outline" size="sm" onClick={() => setConfirmRotate(true)}>
                    <RefreshCw className="h-4 w-4" />
                    轮换令牌
                  </Button>
                )
              ) : (
                <Button size="sm" disabled={busy === 'token'} onClick={handleGenerate}>
                  {busy === 'token' && <Loader2 className="h-4 w-4 animate-spin" />}
                  生成令牌
                </Button>
              )}

              {hasToken &&
                (confirmRevoke ? (
                  <>
                    <Button variant="destructive" size="sm" disabled={busy === 'revoke'} onClick={handleRevoke}>
                      {busy === 'revoke' && <Loader2 className="h-4 w-4 animate-spin" />}
                      确认作废
                    </Button>
                    <Button variant="ghost" size="sm" onClick={() => setConfirmRevoke(false)}>
                      取消
                    </Button>
                  </>
                ) : (
                  <Button variant="ghost" size="sm" onClick={() => setConfirmRevoke(true)}>
                    作废令牌
                  </Button>
                ))}
            </div>

            {confirmRotate && (
              <p className="text-xs text-amber-600 dark:text-amber-400">
                轮换后旧令牌立即失效，手机上已保存旧令牌的页面需要重新扫码。
              </p>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="flex flex-row items-center justify-between">
            <div>
              <CardTitle className="text-base">最近投递</CardTitle>
              <CardDescription>手机上提交后，这里能看到任务进度。</CardDescription>
            </div>
            <Button variant="ghost" size="sm" onClick={() => load(true)} disabled={refreshing}>
              <RefreshCw className={refreshing ? 'h-4 w-4 animate-spin' : 'h-4 w-4'} />
              刷新
            </Button>
          </CardHeader>
          <CardContent>
            {info?.recent?.length ? (
              <div className="divide-y">
                {info.recent.map((item: CaptureRecentItem) => (
                  <div key={item.task_id} className="flex items-start justify-between gap-3 py-2.5">
                    <div className="min-w-0">
                      <div className="truncate text-sm">{item.title || item.video_url}</div>
                      <div className="text-muted-foreground mt-0.5 text-xs">
                        {item.platform_label} · {formatTime(item.created_at)}
                        {item.stage ? ` · ${item.stage}` : ''}
                        {item.progress ? ` · ${item.progress}%` : ''}
                      </div>
                    </div>
                    <span
                      className={`shrink-0 rounded-full px-2 py-0.5 text-xs ${statusClass(item.status)}`}
                    >
                      {item.status_label}
                    </span>
                  </div>
                ))}
              </div>
            ) : (
              <div className="text-muted-foreground text-sm">还没有手机投递记录。</div>
            )}
          </CardContent>
        </Card>

        <div className="text-muted-foreground mt-4 flex items-start gap-2 text-xs leading-relaxed">
          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <span>
            手机打不开时依次检查：① 手机和电脑是否同一个 Wi-Fi；② 电脑端投递开关是否打开；
            ③ 是否选了能访问的地址；④ 电脑防火墙 / 公司网络的设备隔离。
          </span>
        </div>
      </div>
    </ScrollArea>
  )
}
