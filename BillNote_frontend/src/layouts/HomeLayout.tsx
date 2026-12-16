import React, { FC, useEffect, useRef, useState } from 'react'
import { SlidersHorizontal, PanelLeftClose, PanelLeftOpen, History as HistoryIcon } from 'lucide-react'
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from '@/components/ui/tooltip.tsx'

import { Link } from 'react-router-dom'
import { ResizablePanel, ResizablePanelGroup, ResizableHandle } from '@/components/ui/resizable'
import { ScrollArea } from "@/components/ui/scroll-area.tsx"
import type { ImperativePanelHandle } from 'react-resizable-panels'
import { ThemeToggle } from '@/components/ThemeToggle'
import DeviceStatusStrip from '@/components/DeviceStatusStrip'
import logo from '@/assets/icon.svg'

interface IProps {
  NoteForm: React.ReactNode
  Preview: React.ReactNode
  History: React.ReactNode
}

/** 左栏表单最小宽度（px）：再窄下去模型/风格、上传区就会被挤成一团 */
const LEFT_MIN_WIDTH = 280

const HomeLayout: FC<IProps> = ({ NoteForm, Preview, History }) => {
  const [, setShowSettings] = useState(false)
  const [isLeftCollapsed, setIsLeftCollapsed] = useState(false)
  const [isMiddleCollapsed, setIsMiddleCollapsed] = useState(false)
  const leftPanelRef = useRef<ImperativePanelHandle>(null)
  const middlePanelRef = useRef<ImperativePanelHandle>(null)

  // ResizablePanel 的尺寸单位是百分比，这里按窗口宽度把 280px 换算成百分比，
  // 窗口变化时重新计算，保证左栏任何时候都不窄于 LEFT_MIN_WIDTH。
  const calcLeftMinSize = () => {
    if (typeof window === 'undefined') return 20
    const percent = (LEFT_MIN_WIDTH / window.innerWidth) * 100
    // 上限 40：极窄窗口下别把左栏锁死到没有右侧空间
    return Math.min(40, Math.max(16, Math.round(percent)))
  }
  const [leftMinSize, setLeftMinSize] = useState(calcLeftMinSize)

  useEffect(() => {
    const onResize = () => setLeftMinSize(calcLeftMinSize())
    window.addEventListener('resize', onResize)
    return () => window.removeEventListener('resize', onResize)
  }, [])

  // 三栏布局宽度记忆：把比例存到 localStorage，刷新后恢复；折叠态(0)不持久化，避免重载后无法展开
  const LAYOUT_KEY = 'bilinote-home-layout'
  const [savedLayout] = useState<number[] | null>(() => {
    try {
      const raw = localStorage.getItem(LAYOUT_KEY)
      return raw ? (JSON.parse(raw) as number[]) : null
    } catch {
      return null
    }
  })
  const handleLayout = (sizes: number[]) => {
    if (sizes.some(s => s <= 0)) return
    try { localStorage.setItem(LAYOUT_KEY, JSON.stringify(sizes)) } catch { /* ignore */ }
  }

  return (
    <div className="flex h-full flex-col overflow-hidden">
      <ResizablePanelGroup direction="horizontal" className="h-full w-full" onLayout={handleLayout}>
        {/* 左边表单 */}
        <ResizablePanel
          ref={leftPanelRef}
          defaultSize={savedLayout?.[0] ?? 23}
          minSize={leftMinSize}
          maxSize={35}
          collapsible
          collapsedSize={0}
          onCollapse={() => setIsLeftCollapsed(true)}
          onExpand={() => setIsLeftCollapsed(false)}
        >
          <aside className="bg-background text-foreground flex h-full min-h-0 flex-col overflow-hidden border-r border-border">
            <header className="flex h-14 shrink-0 items-center justify-between px-4">
              <div className="flex min-w-0 items-center gap-2">
                <div className="flex h-9 w-9 shrink-0 items-center justify-center overflow-hidden rounded-2xl">
                  <img src={logo} alt="logo" className="h-full w-full object-contain" />
                </div>
                <div className="truncate text-xl font-bold text-gray-800 dark:text-gray-100">BiliNote</div>
              </div>
              <div className="flex shrink-0 items-center gap-1">
                <ThemeToggle />
                <TooltipProvider>
                  <Tooltip>
                    <TooltipTrigger asChild>
                      <button
                        onClick={() => leftPanelRef.current?.collapse()}
                        className="text-muted-foreground hover:text-primary hover:bg-accent cursor-pointer rounded p-1"
                        aria-label="收起工作区"
                      >
                        <PanelLeftClose className="h-5 w-5" />
                      </button>
                    </TooltipTrigger>
                    <TooltipContent>
                      <span>收起工作区</span>
                    </TooltipContent>
                  </Tooltip>
                </TooltipProvider>
                <TooltipProvider>
                  <Tooltip>
                    <TooltipTrigger onClick={() => setShowSettings(true)}>
                      <Link to={'/settings'} aria-label="打开全局配置">
                        <SlidersHorizontal className="text-muted-foreground hover:text-primary cursor-pointer" />
                      </Link>
                    </TooltipTrigger>
                    <TooltipContent>
                      <span>全局配置</span>
                    </TooltipContent>
                  </Tooltip>
                </TooltipProvider>
              </div>
            </header>
            {/* 本次使用 GPU / CPU / 在线转写 + 为什么：放在表单上方，一眼可见且可展开看缺失项 */}
            <DeviceStatusStrip />
            {/* 表单自己管滚动：顶部状态条 + 可滚动字段 + 底部固定操作条 */}
            <div className="min-h-0 flex-1">{NoteForm}</div>
          </aside>
        </ResizablePanel>

        <ResizableHandle />

        {/* 左面板折叠时的展开按钮 */}
        {isLeftCollapsed && (
          <TooltipProvider>
            <Tooltip>
              <TooltipTrigger asChild>
                <button
                  onClick={() => leftPanelRef.current?.expand()}
                  className="bg-background hover:bg-accent flex h-full w-8 shrink-0 items-center justify-center border-r border-border"
                >
                  <PanelLeftOpen className="h-4 w-4 text-muted-foreground" />
                </button>
              </TooltipTrigger>
              <TooltipContent side="right">
                <span>展开工作区</span>
              </TooltipContent>
            </Tooltip>
          </TooltipProvider>
        )}

        {/* 中间历史 */}
        <ResizablePanel
          ref={middlePanelRef}
          defaultSize={savedLayout?.[1] ?? 16}
          minSize={10}
          maxSize={30}
          collapsible
          collapsedSize={0}
          onCollapse={() => setIsMiddleCollapsed(true)}
          onExpand={() => setIsMiddleCollapsed(false)}
        >
          <aside className="bg-background flex h-full flex-col overflow-hidden border-r border-border">
            <header className="flex h-10 shrink-0 items-center justify-between border-b border-border px-3">
              <span className="text-sm font-medium text-gray-600 dark:text-gray-300">生成历史</span>
              <TooltipProvider>
                <Tooltip>
                  <TooltipTrigger asChild>
                    <button
                      onClick={() => middlePanelRef.current?.collapse()}
                      className="text-muted-foreground hover:text-primary hover:bg-accent cursor-pointer rounded p-1"
                    >
                      <PanelLeftClose className="h-4 w-4" />
                    </button>
                  </TooltipTrigger>
                  <TooltipContent>
                    <span>收起历史</span>
                  </TooltipContent>
                </Tooltip>
              </TooltipProvider>
            </header>
            <ScrollArea className="flex-1 overflow-auto">
              <div>{History}</div>
            </ScrollArea>
          </aside>
        </ResizablePanel>

        <ResizableHandle />

        {/* 中间面板折叠时的展开按钮 */}
        {isMiddleCollapsed && (
          <TooltipProvider>
            <Tooltip>
              <TooltipTrigger asChild>
                <button
                  onClick={() => middlePanelRef.current?.expand()}
                  className="bg-background hover:bg-accent flex h-full w-8 shrink-0 items-center justify-center border-r border-border"
                >
                  <HistoryIcon className="h-4 w-4 text-muted-foreground" />
                </button>
              </TooltipTrigger>
              <TooltipContent side="right">
                <span>展开历史</span>
              </TooltipContent>
            </Tooltip>
          </TooltipProvider>
        )}

        {/* 右边预览 */}
        <ResizablePanel defaultSize={savedLayout?.[2] ?? 61} minSize={30}>
          <main className="bg-background flex h-full flex-col overflow-hidden p-6">{Preview}</main>
        </ResizablePanel>
      </ResizablePanelGroup>
    </div>
  )
}

export default HomeLayout
