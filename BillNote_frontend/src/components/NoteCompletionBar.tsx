import { FC, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { CheckCircle2, Copy, FolderOpen, LibraryBig, RotateCcw } from 'lucide-react'
import toast from 'react-hot-toast'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { useTaskStore, type Task } from '@/store/taskStore'
import { formatElapsed } from '@/lib/taskFailure'
import { getResultPaths } from '@/lib/taskResult'
import { exportNoteToVault } from '@/services/knowledge'

/**
 * 生成页成功态顶部的完成条。
 *
 * 任务坞在右下角、可能被用户收起或滚出视野，所以「完成后能做什么」必须
 * 在笔记本身也说一遍：结果目录 / 加入知识库 / 再来一条。
 * 「查看笔记」在这个位置就是当前页面本身，不再重复放按钮。
 */
const NoteCompletionBar: FC<{ task: Task }> = ({ task }) => {
  const navigate = useNavigate()
  const setCurrentTask = useTaskStore(state => state.setCurrentTask)
  const [pathOpen, setPathOpen] = useState(false)
  const [exporting, setExporting] = useState(false)

  const elapsed = (() => {
    if (!task.finishedAt) return null
    const start = new Date(task.createdAt).getTime()
    const end = new Date(task.finishedAt).getTime()
    if (Number.isNaN(start) || Number.isNaN(end)) return null
    return Math.max(0, Math.round((end - start) / 1000))
  })()
  const paths = getResultPaths(task.id, {
    hasTranscript: Boolean(task.artifacts?.transcript),
    audioPath: task.audioMeta?.file_path,
  })

  const handleExport = async () => {
    if (exporting) return
    setExporting(true)
    try {
      const record = await exportNoteToVault(task.id)
      const summaryPath = record?.file_path || ''
      const verbatimPath = record?.verbatim_file_path || ''
      toast.success(
        summaryPath
          ? `已加入知识库：${summaryPath}${verbatimPath ? `；原文：${verbatimPath}` : ''}`
          : '已加入知识库',
      )
    } catch (error: any) {
      toast.error(
        error?.msg || error?.message || '加入知识库失败，请先在「设置 → 知识库」配置存放路径'
      )
    } finally {
      setExporting(false)
    }
  }

  const handleAgain = () => {
    setCurrentTask(null)
    navigate('/')
  }

  const copyPath = async (path: string) => {
    try {
      await navigator.clipboard.writeText(path)
      toast.success('路径已复制')
    } catch {
      toast.error('复制失败，请手动选中路径复制')
    }
  }

  return (
    <div className="mb-2 flex flex-wrap items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50/70 px-3 py-2 text-xs text-emerald-800 dark:border-emerald-900 dark:bg-emerald-950/30 dark:text-emerald-200">
      <span className="flex w-full min-w-0 items-center gap-1.5 sm:w-auto sm:flex-1">
        <CheckCircle2 className="h-3.5 w-3.5 shrink-0" />
        <span className="truncate">
          笔记已生成
          {elapsed !== null ? ` · 用时 ${formatElapsed(elapsed)}` : ''}
        </span>
      </span>
      <div className="flex flex-wrap items-center gap-1.5">
        <Button
          size="sm"
          variant="outline"
          className="h-7 bg-transparent px-2 text-xs"
          onClick={() => setPathOpen(true)}
        >
          <FolderOpen className="h-3.5 w-3.5" />
          结果目录
        </Button>
        <Button
          size="sm"
          variant="outline"
          className="h-7 bg-transparent px-2 text-xs"
          disabled={exporting}
          onClick={handleExport}
        >
          <LibraryBig className="h-3.5 w-3.5" />
          {exporting ? '加入中…' : '加入知识库'}
        </Button>
        <Button size="sm" className="h-7 px-2 text-xs" onClick={handleAgain}>
          <RotateCcw className="h-3.5 w-3.5" />
          再来一条
        </Button>
      </div>

      <Dialog open={pathOpen} onOpenChange={setPathOpen}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>结果所在目录</DialogTitle>
            <DialogDescription>
              浏览器不能直接打开服务器目录，下面是这条笔记的真实文件路径（相对于后端工作目录），可复制后自行打开。
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-2">
            {paths.map(item => (
              <div
                key={item.key}
                className="bg-muted/50 border-border flex items-center gap-2 rounded-md border px-2 py-1.5"
              >
                <span className="text-muted-foreground shrink-0 text-[11px]">{item.label}</span>
                <code className="min-w-0 flex-1 truncate font-mono text-[11px]" title={item.path}>
                  {item.path}
                </code>
                <button
                  type="button"
                  onClick={() => copyPath(item.path)}
                  className="text-muted-foreground hover:text-foreground shrink-0 rounded p-1"
                  aria-label={`复制${item.label}路径`}
                >
                  <Copy className="h-3.5 w-3.5" />
                </button>
              </div>
            ))}
          </div>
          <DialogFooter>
            <Button size="sm" variant="outline" onClick={() => setPathOpen(false)}>
              关闭
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}

export default NoteCompletionBar
