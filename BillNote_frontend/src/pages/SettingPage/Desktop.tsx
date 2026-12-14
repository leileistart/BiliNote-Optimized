import { useCallback, useEffect, useState } from 'react'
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
import { FileText, Laptop, Loader2, Power } from 'lucide-react'
import {
  checkBackendEnvironment,
  getAutostartEnabled,
  isDesktop,
  openBackendLog,
  setAutostartEnabled,
  type BackendEnvCheck,
} from '@/services/desktop'

// 各平台开机自启的落地方式，展示给用户看清「我们只动了什么」
const PLATFORM_HINT: Record<string, string> = {
  windows: '写入当前用户注册表 HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run，不需要管理员权限',
  macos: '写入当前用户 ~/Library/LaunchAgents 下的 LaunchAgent，不需要管理员权限',
  linux: '写入当前用户 ~/.config/autostart 下的 .desktop 文件',
}

export default function DesktopPage() {
  const [enabled, setEnabled] = useState(false)
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [env, setEnv] = useState<BackendEnvCheck | null>(null)
  const [logNotice, setLogNotice] = useState<string | null>(null)

  const refresh = useCallback(async () => {
    if (!isDesktop) {
      setLoading(false)
      return
    }
    setLoading(true)
    setError(null)
    try {
      const [autostart, environment] = await Promise.all([
        getAutostartEnabled(),
        checkBackendEnvironment().catch(() => null),
      ])
      setEnabled(autostart)
      setEnv(environment)
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    refresh()
  }, [refresh])

  const handleToggle = async (next: boolean) => {
    setSaving(true)
    setError(null)
    try {
      await setAutostartEnabled(next)
      setEnabled(next)
    } catch (e) {
      setError(e instanceof Error ? e.message : typeof e === 'string' ? e : '设置开机自启失败')
    } finally {
      setSaving(false)
    }
  }

  const handleOpenLog = async () => {
    setLogNotice(null)
    try {
      const target = await openBackendLog()
      setLogNotice(`已打开：${target}`)
    } catch (e) {
      setLogNotice(typeof e === 'string' ? e : '打开日志失败')
    }
  }

  const platform = env?.platform ?? ''

  return (
    <ScrollArea className="h-full overflow-y-auto bg-background">
      <div className="container mx-auto max-w-3xl px-4 py-8">
        <div className="mb-8">
          <h1 className="text-2xl font-bold">桌面端</h1>
          <p className="text-muted-foreground text-sm">
            常驻托盘、开机自启与本地日志
          </p>
        </div>

        {!isDesktop && (
          <Card className="mb-6 border-amber-300 bg-amber-50">
            <CardContent className="pt-6 text-sm text-amber-900">
              当前是浏览器访问模式，开机自启只能通过桌面版 BiliNote 设置。
            </CardContent>
          </Card>
        )}

        <Card className="mb-6">
          <CardHeader>
            <div className="flex items-center justify-between gap-4">
              <div>
                <CardTitle className="flex items-center gap-2 text-lg">
                  <Power className="h-5 w-5" />
                  开机自启
                </CardTitle>
                <CardDescription>
                  开机后自动启动 BiliNote 并驻留托盘，后端与每日简报调度随应用一起运行。
                </CardDescription>
              </div>
              <div className="flex items-center gap-3">
                {loading ? (
                  <Loader2 className="h-4 w-4 animate-spin text-muted-foreground" />
                ) : (
                  <Badge variant={enabled ? 'default' : 'secondary'}>
                    {enabled ? '已开启' : '已关闭'}
                  </Badge>
                )}
                <Switch
                  checked={enabled}
                  disabled={!isDesktop || loading || saving}
                  onCheckedChange={handleToggle}
                  aria-label="开机自启"
                />
              </div>
            </div>
          </CardHeader>
          <CardContent className="text-sm text-muted-foreground space-y-2">
            <p>默认关闭。开启后由当前用户级启动项拉起，不申请管理员权限，也不会创建系统服务。</p>
            {platform && PLATFORM_HINT[platform] && (
              <p>
                当前平台：{platform === 'windows' ? 'Windows' : platform === 'macos' ? 'macOS' : 'Linux'}，
                {PLATFORM_HINT[platform]}。
              </p>
            )}
            <p>关闭窗口只会把 BiliNote 收进托盘，后端继续运行；要彻底退出请用托盘菜单里的「退出」。</p>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-lg">
              <FileText className="h-5 w-5" />
              后端日志
            </CardTitle>
            <CardDescription>
              后端启动失败时，日志里通常有最直接的报错原因。
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            <div className="rounded bg-muted px-3 py-2 font-mono text-xs break-all">
              {env?.log_path || 'logs/app.log（安装目录下）'}
            </div>
            <div className="flex flex-wrap items-center gap-3">
              <Button
                size="sm"
                variant="outline"
                onClick={handleOpenLog}
                disabled={!isDesktop}
                className="gap-1.5"
              >
                <FileText className="h-4 w-4" />
                打开日志
              </Button>
              <Button size="sm" variant="ghost" onClick={refresh} disabled={!isDesktop || loading}>
                刷新
              </Button>
              {logNotice && (
                <span className="text-xs text-muted-foreground break-all">{logNotice}</span>
              )}
            </div>
            {error && <p className="text-xs text-red-600">{error}</p>}
          </CardContent>
        </Card>

        <p className="mt-8 flex items-center gap-2 text-xs text-muted-foreground">
          <Laptop className="h-4 w-4" />
          单实例：重复双击只会激活已打开的窗口，不会再启动第二套后端。
        </p>
      </div>
    </ScrollArea>
  )
}
