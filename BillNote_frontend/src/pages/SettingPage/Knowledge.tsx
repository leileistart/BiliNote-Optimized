import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  AlertCircle,
  ArrowRight,
  CheckCircle2,
  Clock,
  ExternalLink,
  FileText,
  History,
  Library,
  Loader2,
  RefreshCw,
  Save,
  Upload,
} from 'lucide-react'
import { toast } from 'react-hot-toast'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { ScrollArea } from '@/components/ui/scroll-area'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { Switch } from '@/components/ui/switch'
import { useTaskStore } from '@/store/taskStore'
import {
  DEFAULT_KNOWLEDGE_CONFIG,
  ExportRecord,
  KnowledgeConfig,
  exportNoteToVault,
  getKnowledgeConfig,
  getKnowledgeExports,
  testKnowledgePath,
  updateKnowledgeConfig,
} from '@/services/knowledge'

// 后端约定 0=周一 …… 6=周日
const WEEKDAYS = [
  { value: 0, label: '周一' },
  { value: 1, label: '周二' },
  { value: 2, label: '周三' },
  { value: 3, label: '周四' },
  { value: 4, label: '周五' },
  { value: 5, label: '周六' },
  { value: 6, label: '周日' },
]

const EXPORT_STATUS: Record<ExportRecord['status'], { label: string; className: string }> = {
  success: {
    label: '成功',
    className: 'border-transparent bg-emerald-500/15 text-emerald-600 dark:text-emerald-400',
  },
  conflict: {
    label: '冲突',
    className: 'border-transparent bg-amber-500/15 text-amber-600 dark:text-amber-400',
  },
  failed: { label: '失败', className: '' },
}

function formatExportTime(value: string): string {
  if (!value) return '时间未知'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  })
}

export default function Knowledge() {
  const [config, setConfig] = useState<KnowledgeConfig>(DEFAULT_KNOWLEDGE_CONFIG)
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [formError, setFormError] = useState<string | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)

  const [testingPath, setTestingPath] = useState(false)
  const [pathResult, setPathResult] = useState<{ ok: boolean; message: string } | null>(null)

  const [exports, setExports] = useState<ExportRecord[]>([])
  const [exportsLoading, setExportsLoading] = useState(true)
  const [exportsError, setExportsError] = useState<string | null>(null)

  const [previewOpen, setPreviewOpen] = useState(false)
  const [previewDocId, setPreviewDocId] = useState('')
  const [previewing, setPreviewing] = useState(false)
  const [previewError, setPreviewError] = useState<string | null>(null)

  const tasks = useTaskStore(state => state.tasks)
  const finishedTasks = useMemo(() => tasks.filter(task => task.status === 'SUCCESS'), [tasks])

  const loadExports = useCallback(async () => {
    setExportsLoading(true)
    setExportsError(null)
    try {
      setExports(await getKnowledgeExports())
    } catch {
      setExportsError('暂时读不到导出记录，请稍后点「刷新」再试')
    } finally {
      setExportsLoading(false)
    }
  }, [])

  const loadConfig = useCallback(async () => {
    setLoading(true)
    setLoadError(null)
    try {
      setConfig(await getKnowledgeConfig())
    } catch {
      setLoadError('读取知识库设置失败，请确认后端已更新到支持知识库的版本后重试')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    loadConfig()
    loadExports()
  }, [loadConfig, loadExports])

  const patch = (partial: Partial<KnowledgeConfig>) => {
    setConfig(prev => ({ ...prev, ...partial }))
    // 改过路径后，之前的测试结论就不再可信了
    if ('vault_path' in partial || 'target_folder' in partial) setPathResult(null)
  }

  const handleTestPath = async () => {
    setTestingPath(true)
    setPathResult(null)
    try {
      setPathResult(
        await testKnowledgePath({
          vault_path: config.vault_path.trim(),
          target_folder: config.target_folder.trim(),
        }),
      )
    } catch (error: any) {
      // 后端校验失败时会把中文原因放在 msg 里，直接就地展示
      setPathResult({
        ok: false,
        message: error?.msg || '路径检测失败，请检查后重试',
      })
    } finally {
      setTestingPath(false)
    }
  }

  const handleSave = async () => {
    setSaving(true)
    setFormError(null)
    try {
      const saved = await updateKnowledgeConfig({
        ...config,
        vault_path: config.vault_path.trim(),
        target_folder: config.target_folder.trim(),
        webhook_url: config.webhook_url.trim(),
      })
      setConfig(saved)
      toast.success('知识库设置已保存')
    } catch (error: any) {
      setFormError(error?.msg || '保存失败，请稍后再试')
    } finally {
      setSaving(false)
    }
  }

  const openPreview = () => {
    setPreviewError(null)
    if (!previewDocId) setPreviewDocId(finishedTasks[0]?.id || '')
    setPreviewOpen(true)
  }

  const handlePreviewExport = async () => {
    const documentId = previewDocId.trim()
    if (!documentId) {
      setPreviewError('请先选择一篇笔记，或填入文档 ID')
      return
    }
    setPreviewing(true)
    setPreviewError(null)
    try {
      const record = await exportNoteToVault(documentId)
      if (record?.status === 'failed') {
        setPreviewError(record.error || '导出失败，请检查 vault 路径是否可写')
      } else if (record?.status === 'conflict') {
        toast.success('目标位置已有同名文件，已按冲突处理，详见导出记录')
      } else {
        toast.success(
          record?.verbatim_file_path
            ? `已导出到 Obsidian（总结 + 原文）：${record.verbatim_file_path}`
            : '已导出到 Obsidian',
        )
      }
      setPreviewOpen(false)
      loadExports()
    } catch (error: any) {
      setPreviewError(error?.msg || '导出失败，请稍后再试')
    } finally {
      setPreviewing(false)
    }
  }

  if (loading) {
    return (
      <div className="bg-background flex h-full items-center justify-center">
        <div className="text-muted-foreground flex items-center gap-2 text-sm">
          <Loader2 className="h-4 w-4 animate-spin" />
          正在读取知识库设置…
        </div>
      </div>
    )
  }

  return (
    <ScrollArea className="bg-background text-foreground h-full">
      <div className="mx-auto w-full max-w-3xl px-4 py-6 sm:px-6 sm:py-8">
        <header className="mb-6">
          <h1 className="flex items-center gap-2 text-2xl font-semibold">
            <Library className="h-5 w-5 text-primary" />
            知识库
          </h1>
          <p className="text-muted-foreground mt-1 text-sm">
            把 BiliNote 生成的笔记自动收进你的 Obsidian 笔记库，并每天整理一篇简报。
          </p>
        </header>

        {loadError && (
          <Alert variant="destructive" className="mb-5">
            <AlertCircle className="h-4 w-4" />
            <AlertDescription className="flex flex-wrap items-center gap-2">
              <span>{loadError}</span>
              <Button variant="outline" size="sm" onClick={loadConfig}>
                重新加载
              </Button>
            </AlertDescription>
          </Alert>
        )}

        {/* 简报入口 */}
        <div className="border-border bg-card mb-5 flex flex-col gap-3 rounded-xl border p-4 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-start gap-3">
            <div className="bg-primary/10 text-primary flex h-9 w-9 shrink-0 items-center justify-center rounded-lg">
              <Clock className="h-4 w-4" />
            </div>
            <div>
              <p className="text-sm font-medium">每日简报</p>
              <p className="text-muted-foreground mt-0.5 text-xs">
                每天 {config.daily_brief_time || '21:30'} 自动汇总当天新增笔记，失败可重新生成。
              </p>
            </div>
          </div>
          <Button variant="outline" size="sm" asChild className="shrink-0">
            <Link to="/briefing" state={{ from: '/settings/knowledge' }}>
              查看今日简报
              <ArrowRight className="ml-1 h-4 w-4" />
            </Link>
          </Button>
        </div>

        <Card>
          <CardHeader>
            <CardTitle className="text-lg">导出设置</CardTitle>
            <CardDescription>决定笔记存到哪里、什么时候自动同步。</CardDescription>
          </CardHeader>
          <CardContent className="space-y-6">
            <div className="flex items-start justify-between gap-4">
              <div>
                <Label htmlFor="knowledge-enabled">启用知识库流水线</Label>
                <p className="text-muted-foreground mt-1 text-xs">
                  总开关。关掉后自动导出、webhook 和定时简报都会暂停。
                </p>
              </div>
              <Switch
                id="knowledge-enabled"
                checked={config.enabled}
                onCheckedChange={checked => patch({ enabled: checked })}
              />
            </div>

            <div className="space-y-2">
              <Label htmlFor="vault-path">Obsidian 笔记库路径</Label>
              <p className="text-muted-foreground text-xs">
                告诉 BiliNote 你的 Obsidian 笔记库放在电脑哪个文件夹，笔记会写到这里。
              </p>
              <div className="flex flex-col gap-2 sm:flex-row">
                <Input
                  id="vault-path"
                  placeholder="例如 /Users/你的名字/Documents/Obsidian/MyVault"
                  value={config.vault_path}
                  onChange={e => patch({ vault_path: e.target.value })}
                  className="font-mono text-sm"
                  aria-invalid={pathResult ? !pathResult.ok : undefined}
                />
                <Button
                  type="button"
                  variant="outline"
                  onClick={handleTestPath}
                  disabled={testingPath || !config.vault_path.trim()}
                  className="shrink-0"
                >
                  {testingPath ? (
                    <Loader2 className="mr-1 h-4 w-4 animate-spin" />
                  ) : (
                    <CheckCircle2 className="mr-1 h-4 w-4" />
                  )}
                  测试路径
                </Button>
              </div>
              {pathResult && (
                <p
                  className={
                    pathResult.ok
                      ? 'text-xs text-emerald-600 dark:text-emerald-400'
                      : 'text-destructive text-xs'
                  }
                >
                  {pathResult.message}
                </p>
              )}
            </div>

            <div className="space-y-2">
              <Label htmlFor="target-folder">笔记库里的目标文件夹</Label>
              <p className="text-muted-foreground text-xs">
                笔记会放进这个子文件夹，留空则直接放在笔记库根目录。
              </p>
              <Input
                id="target-folder"
                placeholder="BiliNote/Inbox"
                value={config.target_folder}
                onChange={e => patch({ target_folder: e.target.value })}
                className="font-mono text-sm"
              />
            </div>

            <div className="flex items-start justify-between gap-4">
              <div>
                <Label htmlFor="auto-export">自动导出新笔记</Label>
                <p className="text-muted-foreground mt-1 text-xs">
                  每生成完一篇笔记就自动写进 Obsidian，不用手动点。
                </p>
              </div>
              <Switch
                id="auto-export"
                checked={config.auto_export}
                onCheckedChange={checked => patch({ auto_export: checked })}
                disabled={!config.enabled}
              />
            </div>

            <div className="border-border space-y-3 border-t pt-5">
              <div className="flex items-start justify-between gap-4">
                <div>
                  <Label htmlFor="webhook-enabled">推送到 webhook</Label>
                  <p className="text-muted-foreground mt-1 text-xs">
                    导出成功后把笔记信息发到你自己的服务，例如 Notion、飞书或自动化脚本。
                  </p>
                </div>
                <Switch
                  id="webhook-enabled"
                  checked={config.webhook_enabled}
                  onCheckedChange={checked => patch({ webhook_enabled: checked })}
                  disabled={!config.enabled}
                />
              </div>
              <div className="space-y-2">
                <Label htmlFor="webhook-url">Webhook 地址</Label>
                <p className="text-muted-foreground text-xs">
                  填一个能接收 POST 请求的网址，不填则不会推送。
                </p>
                <Input
                  id="webhook-url"
                  placeholder="https://example.com/hooks/bilinote"
                  value={config.webhook_url}
                  onChange={e => patch({ webhook_url: e.target.value })}
                  disabled={!config.enabled || !config.webhook_enabled}
                  className="font-mono text-sm"
                />
              </div>
            </div>

            <div className="border-border space-y-4 border-t pt-5">
              <div className="flex flex-col gap-2 sm:flex-row sm:items-end sm:justify-between">
                <div className="space-y-2">
                  <Label htmlFor="briefing-time">每日简报时间</Label>
                  <p className="text-muted-foreground text-xs">
                    每天到这个点，自动把当天新增的笔记整理成一篇简报。
                  </p>
                </div>
                <Input
                  id="briefing-time"
                  type="time"
                  value={config.daily_brief_time}
                  onChange={e => patch({ daily_brief_time: e.target.value })}
                  disabled={!config.enabled}
                  className="w-full sm:w-32"
                />
              </div>

              <div className="flex flex-col gap-2 sm:flex-row sm:items-end sm:justify-between">
                <div className="space-y-2">
                  <Label>每周回顾时间</Label>
                  <p className="text-muted-foreground text-xs">
                    每周固定这一天，把本周的笔记汇总成一篇回顾。
                  </p>
                </div>
                <div className="flex gap-2">
                  <Select
                    value={String(config.weekly_review_day)}
                    onValueChange={value => patch({ weekly_review_day: Number(value) })}
                    disabled={!config.enabled}
                  >
                    <SelectTrigger className="w-24">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      {WEEKDAYS.map(day => (
                        <SelectItem key={day.value} value={String(day.value)}>
                          {day.label}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                  <Input
                    type="time"
                    value={config.weekly_review_time}
                    onChange={e => patch({ weekly_review_time: e.target.value })}
                    disabled={!config.enabled}
                    className="w-32"
                    aria-label="每周回顾时间"
                  />
                </div>
              </div>
            </div>

            {formError && (
              <Alert variant="destructive">
                <AlertCircle className="h-4 w-4" />
                <AlertDescription>{formError}</AlertDescription>
              </Alert>
            )}

            <div className="flex justify-end">
              <Button onClick={handleSave} disabled={saving}>
                {saving ? (
                  <Loader2 className="mr-1 h-4 w-4 animate-spin" />
                ) : (
                  <Save className="mr-1 h-4 w-4" />
                )}
                保存设置
              </Button>
            </div>
          </CardContent>
        </Card>

        <Card className="mt-5">
          <CardHeader>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <CardTitle className="flex items-center gap-2 text-lg">
                  <History className="h-4 w-4" />
                  最近导出
                </CardTitle>
                <CardDescription className="mt-1">
                  看看笔记有没有真的写进你的 Obsidian 笔记库。
                </CardDescription>
              </div>
              <div className="flex items-center gap-2">
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={loadExports}
                  disabled={exportsLoading}
                  title="刷新导出记录"
                >
                  <RefreshCw className={exportsLoading ? 'h-4 w-4 animate-spin' : 'h-4 w-4'} />
                </Button>
                <Button variant="outline" size="sm" onClick={openPreview}>
                  <Upload className="mr-1 h-4 w-4" />
                  预览一次导出
                </Button>
              </div>
            </div>
          </CardHeader>
          <CardContent>
            {exportsLoading ? (
              <div className="text-muted-foreground flex items-center gap-2 py-6 text-sm">
                <Loader2 className="h-4 w-4 animate-spin" />
                正在加载导出记录…
              </div>
            ) : exportsError ? (
              <div className="text-destructive flex items-center gap-2 py-6 text-sm">
                <AlertCircle className="h-4 w-4" />
                {exportsError}
              </div>
            ) : exports.length === 0 ? (
              <div className="border-border flex flex-col items-center gap-2 rounded-lg border border-dashed py-8 text-center">
                <FileText className="text-muted-foreground h-6 w-6" />
                <p className="text-sm font-medium">还没有导出记录</p>
                <p className="text-muted-foreground text-xs">
                  生成第一篇笔记，或用「预览一次导出」试一下。
                </p>
              </div>
            ) : (
              <ul className="divide-border divide-y">
                {exports.map(record => {
                  const status = EXPORT_STATUS[record.status] || EXPORT_STATUS.failed
                  return (
                    <li key={record.id} className="flex flex-col gap-1 py-3 first:pt-0 last:pb-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-muted-foreground text-xs">
                          {formatExportTime(record.exported_at)}
                        </span>
                        <Badge
                          variant={record.status === 'failed' ? 'destructive' : 'outline'}
                          className={status.className}
                        >
                          {status.label}
                        </Badge>
                        {record.document_id && (
                          <span
                            className="text-muted-foreground min-w-0 flex-1 truncate font-mono text-xs"
                            title={`文档 ID：${record.document_id}`}
                          >
                            {record.document_id}
                          </span>
                        )}
                      </div>
                      <p
                        className="text-muted-foreground truncate font-mono text-xs"
                        title={record.file_path}
                      >
                        {record.file_path || '（未写入文件）'}
                      </p>
                      {record.verbatim_file_path && (
                        <p
                          className="text-muted-foreground truncate font-mono text-xs"
                          title={record.verbatim_file_path}
                        >
                          原文：{record.verbatim_file_path}
                        </p>
                      )}
                      {record.status === 'failed' && record.error && (
                        <p className="text-destructive break-words text-xs">{record.error}</p>
                      )}
                    </li>
                  )
                })}
              </ul>
            )}
          </CardContent>
        </Card>

        <Dialog open={previewOpen} onOpenChange={setPreviewOpen}>
          <DialogContent className="sm:max-w-md">
            <DialogHeader>
              <DialogTitle>预览一次导出</DialogTitle>
              <DialogDescription>
                立刻把一篇已生成的笔记写进 Obsidian，用来确认路径和格式是否正常。
              </DialogDescription>
            </DialogHeader>
            <div className="space-y-3">
              <div className="space-y-2">
                <Label>选择一篇已生成的笔记</Label>
                {finishedTasks.length > 0 ? (
                  <Select value={previewDocId} onValueChange={setPreviewDocId}>
                    <SelectTrigger className="w-full">
                      <SelectValue placeholder="选择笔记" />
                    </SelectTrigger>
                    <SelectContent>
                      {finishedTasks.map(task => (
                        <SelectItem key={task.id} value={task.id}>
                          {task.audioMeta?.title || '未命名笔记'}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                ) : (
                  <p className="text-muted-foreground text-xs">
                    本地还没有已完成的笔记，可以直接填入文档 ID 测试。
                  </p>
                )}
              </div>
              <div className="space-y-2">
                <Label htmlFor="preview-doc-id">文档 ID</Label>
                <Input
                  id="preview-doc-id"
                  value={previewDocId}
                  onChange={e => setPreviewDocId(e.target.value)}
                  placeholder="笔记的文档 ID"
                  className="font-mono text-sm"
                />
              </div>
              {previewError && (
                <Alert variant="destructive">
                  <AlertCircle className="h-4 w-4" />
                  <AlertDescription>{previewError}</AlertDescription>
                </Alert>
              )}
            </div>
            <DialogFooter>
              <Button variant="outline" onClick={() => setPreviewOpen(false)} disabled={previewing}>
                取消
              </Button>
              <Button onClick={handlePreviewExport} disabled={previewing}>
                {previewing ? (
                  <Loader2 className="mr-1 h-4 w-4 animate-spin" />
                ) : (
                  <ExternalLink className="mr-1 h-4 w-4" />
                )}
                开始导出
              </Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>
      </div>
    </ScrollArea>
  )
}
