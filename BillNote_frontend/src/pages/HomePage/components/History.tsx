import NoteHistory from '@/pages/HomePage/components/NoteHistory.tsx'
import { useTaskStore } from '@/store/taskStore'

const History = () => {
  const currentTaskId = useTaskStore(state => state.currentTaskId)
  const setCurrentTask = useTaskStore(state => state.setCurrentTask)

  // 面板头由 HomeLayout 提供；HomeLayout 的 ScrollArea 内容高度是 auto，
  // 这里显式按「面板高度 - 40px 面板头」撑满，列表才能在自身内部单层滚动。
  return (
    <div className="flex h-[calc(100dvh-2.5rem)] min-h-0 flex-col">
      <NoteHistory onSelect={setCurrentTask} selectedId={currentTaskId} />
    </div>
  )
}

export default History
