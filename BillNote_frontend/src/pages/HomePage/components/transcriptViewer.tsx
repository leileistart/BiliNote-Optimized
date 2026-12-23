"use client"

import { useTaskStore } from "@/store/taskStore"
import { useEffect, useState, useRef } from "react"
import { cn } from "@/lib/utils"
import {ScrollArea} from "@/components/ui/scroll-area.tsx";

interface Segment {
  start: number
  end: number
  text: string
  speaker?: string
}

interface Task {
  transcript?: {
    segments?: Segment[]
  }
}

interface TranscriptViewerProps {
  /** 传入时展示指定片段（笔记库详情页），不传则沿用生成页当前任务 */
  segments?: Segment[]
}

const TranscriptViewer = ({ segments }: TranscriptViewerProps) => {
  const getCurrentTask = useTaskStore((state) => state.getCurrentTask)
  const currentTaskId = useTaskStore((state) => state.currentTaskId)
  const [task, setTask] = useState<Task | null>(null)
  const [activeSegment, setActiveSegment] = useState<number | null>(null)
  const segmentRefs = useRef<(HTMLDivElement | null)[]>([])

  useEffect(() => {
    setTask(getCurrentTask())
  }, [currentTaskId, getCurrentTask])

  const activeSegments = segments ?? task?.transcript?.segments ?? []

  const formatTime = (seconds: number): string => {
    const mins = Math.floor(seconds / 60)
    const secs = Math.floor(seconds % 60)
    return `${mins}:${secs.toString().padStart(2, "0")}`
  }

  return (
      <div className="transcript-viewer bg-background flex h-full w-full flex-col  rounded-md border border-border p-4 shadow-sm">
        <h2 className="mb-4 text-lg font-medium">转写</h2>
        {activeSegments.length === 0 ? (
            <div className="flex h-full items-center justify-center text-muted-foreground">暂无转写内容</div>
        ) : (
            <>
            <div className="mb-3 grid grid-cols-[80px_1fr] gap-2 border-b pb-2 text-xs font-medium text-muted-foreground">
                <div>时间</div>
                <div>内容</div>
              </div>
            <ScrollArea className="w-full overflow-y-auto">

              <div className="space-y-1">
                {activeSegments.map((segment, index) => (
                    <div
                        key={index}
                        ref={(el) => (segmentRefs.current[index] = el)}
                        className={cn(
                            "grid grid-cols-[80px_1fr] gap-2 rounded-md p-2 transition-colors hover:bg-muted/50",
                            activeSegment === index && "bg-muted",
                        )}
                        aria-current={activeSegment === index ? "true" : undefined}
                        onClick={() => setActiveSegment(index)}
                    >
                      <div className="flex items-center text-xs text-muted-foreground">
                        <span>{formatTime(segment.start)}</span>
                      </div>

                      <div className="text-sm leading-relaxed text-foreground">
                        {segment.speaker && (
                            <span className="mr-2 rounded bg-muted px-1.5 py-0.5 text-xs font-medium text-muted-foreground">
                      {segment.speaker}
                    </span>
                        )}
                        {segment.text}
                      </div>
                    </div>
                ))}
              </div>
            </ScrollArea>

            </>
        )}


        {activeSegments.length > 0 && (
            <div className="mt-4 flex justify-between border-t pt-3 text-xs text-muted-foreground">
              <span>共 {activeSegments.length} 条片段</span>
              <span>总时长: {formatTime(activeSegments[activeSegments.length - 1]?.end || 0)}</span>
            </div>
        )}
      </div>
  )
}

export default TranscriptViewer
