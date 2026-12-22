import { useMemo } from 'react'
import { Link } from 'react-router-dom'
import { ArrowUpRight, ListChecks } from 'lucide-react'
import NoteHistory from '@/pages/HomePage/components/NoteHistory.tsx'
import { useTaskStore } from '@/store/taskStore'
import { useWorkspaceStore } from '@/store/workspaceStore'
import { isActiveGroup } from '@/lib/workspace'

const History = () => {
  const currentTaskId = useTaskStore(state => state.currentTaskId)
  const setCurrentTask = useTaskStore(state => state.setCurrentTask)

  const serverTasks = useWorkspaceStore(state => state.serverTasks)
  const tasksTotal = useWorkspaceStore(state => state.tasksTotal)
  const serverAvailable = useWorkspaceStore(state => state.serverAvailable)
  const activeServer = useMemo(
    () => serverTasks.filter(task => isActiveGroup(task.group)).length,
    [serverTasks],
  )

  // 面板头由 HomeLayout 提供；高度由父级 flex 链决定（不再写死 100dvh，避免小屏 / 动态视口下滚动断裂）。
  return (
    <div className="flex h-full min-h-0 flex-col">
      {/* 计数口径：本栏只列本机生成记录，服务端任务在「处理队列」。
          把服务端条数直接摆出来并给出跳转，避免出现「队列 4 条、生成页 0 条」的错觉。 */}
      <Link
        to="/queue"
        title="服务端队列：打开处理队列"
        className="text-muted-foreground hover:bg-accent hover:text-foreground mx-2 mt-2 flex shrink-0 items-center gap-1.5 rounded-md border border-border px-2 py-1.5 text-[11px]"
      >
        <ListChecks className="h-3.5 w-3.5 shrink-0" />
        <span className="min-w-0 flex-1 truncate">
          {serverAvailable === false ? (
            '队列暂不可用'
          ) : (
            <>
              队列 <span className="text-foreground font-medium tabular-nums">{tasksTotal}</span> 条
              {activeServer > 0 && <span className="text-primary"> · 进行中 {activeServer}</span>}
            </>
          )}
        </span>
        <ArrowUpRight className="h-3.5 w-3.5 shrink-0" />
      </Link>
      <p className="text-muted-foreground shrink-0 px-2.5 pt-1.5 pb-1 text-[10px]">
        仅本机生成历史
      </p>
      <div className="min-h-0 flex-1">
        <NoteHistory onSelect={setCurrentTask} selectedId={currentTaskId} />
      </div>
    </div>
  )
}

export default History
