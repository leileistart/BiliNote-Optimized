import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, useLocation } from 'react-router-dom'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import {
  AlertCircle,
  ArrowLeft,
  CalendarDays,
  ExternalLink,
  FileText,
  Loader2,
  Moon,
  RefreshCw,
} from 'lucide-react'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { useIsDark } from '@/hooks/useTheme'
import { cn } from '@/lib/utils'
import { createMarkdownComponents } from '@/pages/HomePage/components/note-reading/markdown'
import {
  Briefing as BriefingData,
  BriefingType,
  DEFAULT_KNOWLEDGE_CONFIG,
  ExportRecord,
  getBriefing,
  getKnowledgeConfig,
  runBriefing,
} from '@/services/knowledge'

type ViewStatus = 'loading' | 'ready' | 'empty' | 'failed' | 'generating'

/** 日报 / 周报切换：请求参数 type 与页面标题一起切换 */
const BRIEFING_TABS: Array<{ value: BriefingType; label: string }> = [
  { value: 'daily', label: '日报' },
  { value: 'weekly', label: '周报' },
]

const WEEKDAY_LABELS = ['周一', '周二', '周三', '周四', '周五', '周六', '周日']

/** 后端静态资源根地址：简报里的截图与阅读页走同一条图片地址规则 */
const BASE_URL = (String(import.meta.env.VITE_API_BASE_URL || '').replace('/api', '') || '').replace(
  /\/$/,
  '',
)

/** 后端给了 obsidian_uri 就直接用，否则用简报文件路径拼一个 open 链接 */
function buildObsidianUri(briefing: BriefingData | null): string | null {
  if (!briefing) return null
  if (briefing.obsidian_uri) return briefing.obsidian_uri
  if (briefing.path) return `obsidian://open?path=${encodeURIComponent(briefing.path)}`
  return null
}

/** 取当天最近的一条导出记录——后端用它的 status 表示简报这次生成的结果 */
function latestRecord(briefing: BriefingData | null): ExportRecord | null {
  const records = briefing?.records
  if (!records || records.length === 0) return null
  return [...records].sort(
    (a, b) => new Date(b.exported_at || 0).getTime() - new Date(a.exported_at || 0).getTime(),
  )[0]
}

function formatGeneratedAt(value?: string | null): string {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  })
}

export default function Briefing() {
  const location = useLocation()
  // 返回按来源走：从知识库设置进来就回设置，其他入口（工作台首页 / 侧栏）都回工作台首页
  const from = (location.state as { from?: string } | null)?.from
  const backTo = from || '/inbox'
  const backLabel = from?.startsWith('/settings') ? '返回知识库设置' : '返回工作台首页'

  const [briefing, setBriefing] = useState<BriefingData | null>(null)
  const [briefingType, setBriefingType] = useState<BriefingType>('daily')
  const [status, setStatus] = useState<ViewStatus>('loading')
  const [errorText, setErrorText] = useState<string | null>(null)
  const [config, setConfig] = useState(DEFAULT_KNOWLEDGE_CONFIG)
  const [retrying, setRetrying] = useState(false)

  const dark = useIsDark()
  // 与阅读页共用同一套 Markdown 组件：标题层级、引用、代码块、截图样式完全一致
  const markdownComponents = useMemo(
    () => createMarkdownComponents({ baseUrl: BASE_URL, dark }),
    [dark],
  )

  const applyBriefing = useCallback((data: BriefingData | null) => {
    setBriefing(data)
    const record = latestRecord(data)
    // 最近一次生成失败 → 失败态（文件不存在时也要让用户看到原因和重试）
    if (record?.status === 'failed') {
      setStatus('failed')
      setErrorText(record.error || data?.error || '生成简报时出错了')
      return
    }
    setErrorText(null)
    setStatus(data?.exists ? 'ready' : 'empty')
  }, [])

  const load = useCallback(async () => {
    setStatus('loading')
    setErrorText(null)
    // 时间只用于空态文案，取不到就用默认值
    getKnowledgeConfig()
      .then(next => setConfig(next))
      .catch(() => {})
    try {
      applyBriefing(await getBriefing(briefingType))
    } catch (error: any) {
      setStatus('failed')
      setErrorText(error?.msg || '暂时读不到简报，请稍后重试')
    }
  }, [applyBriefing, briefingType])

  useEffect(() => {
    load()
  }, [load])

  const handleRetry = async () => {
    setRetrying(true)
    setErrorText(null)
    try {
      const data = await runBriefing(briefingType)
      if (data) {
        applyBriefing(data)
      } else {
        // 后端只是接单时，再取一次最新简报；还没有内容就展示「生成中」
        const latest = await getBriefing(briefingType)
        if (latest?.exists || latestRecord(latest)?.status === 'failed') {
          applyBriefing(latest)
        } else {
          setBriefing(null)
          setStatus('generating')
        }
      }
    } catch (error: any) {
      setStatus('failed')
      setErrorText(error?.msg || '重新生成失败，请稍后再试')
    } finally {
      setRetrying(false)
    }
  }

  const isDaily = briefingType === 'daily'
  const obsidianUri = buildObsidianUri(briefing)
  const today = new Date().toLocaleDateString('zh-CN', {
    year: 'numeric',
    month: 'long',
    day: 'numeric',
  })
  const scheduleText = isDaily
    ? `今晚 ${config.daily_brief_time || '21:30'} 生成`
    : `${WEEKDAY_LABELS[config.weekly_review_day] || '周日'} ${config.weekly_review_time || '20:00'} 生成`

  return (
    <div className="bg-background text-foreground flex h-full flex-col overflow-hidden">
      <header className="border-border bg-background flex h-16 shrink-0 items-center justify-between border-b px-4 sm:px-6">
        <div className="flex min-w-0 items-center gap-3">
          <Button variant="ghost" size="icon" asChild title={backLabel}>
            <Link to={backTo}>
              <ArrowLeft className="h-4 w-4" />
            </Link>
          </Button>
          <div className="min-w-0">
            <h1 className="truncate text-lg font-semibold">{isDaily ? '每日简报' : '每周回顾'}</h1>
            <p className="text-muted-foreground truncate text-xs">
              {isDaily ? today : '本周知识回顾'}
            </p>
          </div>
          <div
            className="bg-muted flex shrink-0 items-center gap-0.5 rounded-md p-0.5"
            role="tablist"
            aria-label="简报类型"
          >
            {BRIEFING_TABS.map(tab => (
              <button
                key={tab.value}
                type="button"
                role="tab"
                aria-selected={briefingType === tab.value}
                onClick={() => setBriefingType(tab.value)}
                className={cn(
                  'rounded px-2.5 py-1 text-xs font-medium transition-colors',
                  briefingType === tab.value
                    ? 'bg-background text-foreground shadow-xs'
                    : 'text-muted-foreground hover:text-foreground',
                )}
              >
                {tab.label}
              </button>
            ))}
          </div>
        </div>
        <div className="flex items-center gap-2">
          {status === 'failed' && (
            <Button size="sm" onClick={handleRetry} disabled={retrying}>
              {retrying ? (
                <Loader2 className="mr-1 h-4 w-4 animate-spin" />
              ) : (
                <RefreshCw className="mr-1 h-4 w-4" />
              )}
              重试
            </Button>
          )}
          {status === 'ready' && obsidianUri && (
            <Button size="sm" asChild>
              <a href={obsidianUri}>
                <ExternalLink className="mr-1 h-4 w-4" />
                在 Obsidian 打开
              </a>
            </Button>
          )}
        </div>
      </header>

      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto w-full max-w-[760px] px-4 py-6 sm:px-6 sm:py-8">
          {status === 'loading' && (
            <Card>
              <CardContent className="flex flex-col items-center gap-3 py-16 text-center">
                <Loader2 className="text-muted-foreground h-6 w-6 animate-spin" />
                <p className="text-muted-foreground text-sm">正在打开今天的简报…</p>
              </CardContent>
            </Card>
          )}

          {status === 'generating' && (
            <Card>
              <CardContent className="flex flex-col items-center gap-3 py-16 text-center">
                <Loader2 className="text-primary h-6 w-6 animate-spin" />
                <p className="text-sm font-medium">简报正在生成中</p>
                <p className="text-muted-foreground text-xs">
                  整理当天笔记需要一点时间，稍后刷新就能看到。
                </p>
                <Button variant="outline" size="sm" onClick={load} className="mt-2">
                  <RefreshCw className="mr-1 h-4 w-4" />
                  刷新看看
                </Button>
              </CardContent>
            </Card>
          )}

          {status === 'empty' && (
            <Card>
              <CardContent className="flex flex-col items-center gap-3 py-16 text-center">
                <div className="bg-muted text-muted-foreground flex h-12 w-12 items-center justify-center rounded-full">
                  <Moon className="h-6 w-6" />
                </div>
                <p className="text-base font-medium">{scheduleText}</p>
                <p className="text-muted-foreground max-w-sm text-sm">
                  {isDaily
                    ? '今天还没有简报。到了时间，BiliNote 会把今天新增的笔记整理成一篇文章。'
                    : '这周还没有回顾。到了时间，BiliNote 会把本周新增的笔记整理成一篇周报。'}
                </p>
                <Button variant="outline" size="sm" onClick={load} className="mt-2">
                  <RefreshCw className="mr-1 h-4 w-4" />
                  刷新
                </Button>
              </CardContent>
            </Card>
          )}

          {status === 'failed' && (
            <Card>
              <CardContent className="space-y-4 py-8">
                <Alert variant="destructive">
                  <AlertCircle className="h-4 w-4" />
                  <AlertTitle>{isDaily ? '今天的简报没有生成成功' : '这周的回顾没有生成成功'}</AlertTitle>
                  <AlertDescription>
                    {errorText || '请检查 Obsidian 路径是否可写，然后重新生成。'}
                  </AlertDescription>
                </Alert>
                <div className="flex flex-wrap items-center gap-2">
                  <Button onClick={handleRetry} disabled={retrying}>
                    {retrying ? (
                      <Loader2 className="mr-1 h-4 w-4 animate-spin" />
                    ) : (
                      <RefreshCw className="mr-1 h-4 w-4" />
                    )}
                    重新生成
                  </Button>
                  <Button variant="outline" asChild>
                    <Link to="/settings/knowledge">检查知识库设置</Link>
                  </Button>
                </div>
              </CardContent>
            </Card>
          )}

          {status === 'ready' && briefing && (
            <div className="space-y-4">
              <Card>
                <CardContent className="flex flex-wrap items-center justify-between gap-3 py-4">
                  <div className="flex min-w-0 items-center gap-3">
                    <div className="bg-primary/10 text-primary flex h-10 w-10 shrink-0 items-center justify-center rounded-lg">
                      <CalendarDays className="h-5 w-5" />
                    </div>
                    <div className="min-w-0">
                      <p className="truncate text-sm font-medium">{isDaily ? '今日简报' : '每周回顾'}</p>
                      <p className="text-muted-foreground truncate text-xs">
                        {briefing.generated_at
                          ? `生成于 ${formatGeneratedAt(briefing.generated_at)}`
                          : [briefing.date, briefing.week].filter(Boolean).join(' · ')}
                      </p>
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <Badge variant="secondary">已就绪</Badge>
                    <Button variant="ghost" size="sm" onClick={load} title="刷新简报">
                      <RefreshCw className="h-4 w-4" />
                    </Button>
                  </div>
                </CardContent>
              </Card>

              <Card>
                <CardContent className="py-6">
                  <div className="note-prose">
                    <ReactMarkdown remarkPlugins={[remarkGfm]} components={markdownComponents}>
                      {briefing.content || ''}
                    </ReactMarkdown>
                  </div>

                  {briefing.path && (
                    <div className="border-border mt-6 flex items-start gap-2 border-t pt-4">
                      <FileText className="text-muted-foreground mt-0.5 h-4 w-4 shrink-0" />
                      <p
                        className="text-muted-foreground break-all font-mono text-xs"
                        title={briefing.path}
                      >
                        {briefing.path}
                      </p>
                    </div>
                  )}
                  {obsidianUri && (
                    <Button variant="outline" size="sm" asChild className="mt-4">
                      <a href={obsidianUri}>
                        <ExternalLink className="mr-1 h-4 w-4" />
                        在 Obsidian 打开
                      </a>
                    </Button>
                  )}
                </CardContent>
              </Card>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
