import NoteHistory from '@/pages/HomePage/components/NoteHistory.tsx'
import { useTaskStore } from '@/store/taskStore'

const History = () => {
  const currentTaskId = useTaskStore(state => state.currentTaskId)
  const setCurrentTask = useTaskStore(state => state.setCurrentTask)

  // 面板头由 HomeLayout 提供；高度由父级 flex 链决定（不再写死 100dvh，避免小屏 / 动态视口下滚动断裂）。
  return (
    <div className="flex h-full min-h-0 flex-col">
      <NoteHistory onSelect={setCurrentTask} selectedId={currentTaskId} />
    </div>
  )
}

export default History
