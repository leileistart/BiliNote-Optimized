import React, { FC, useEffect, useRef, useState } from 'react'
import {
  SlidersHorizontal,
  PanelLeftClose,
  PanelLeftOpen,
  History as HistoryIcon,
  Sparkles,
} from 'lucide-react'
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from '@/components/ui/tooltip.tsx'

import { Link } from 'react-router-dom'
import { ResizablePanel, ResizablePanelGroup, ResizableHandle } from '@/components/ui/resizable'
import type { ImperativePanelHandle } from 'react-resizable-panels'
import { ThemeToggle } from '@/components/ThemeToggle'
import { EVENTS, STORAGE_KEYS } from '@/lib/brand'
import ViewSwitch from '@/components/ViewSwitch'
import DeviceStatusStrip from '@/components/DeviceStatusStrip'
import { cn } from '@/lib/utils'
import logo from '@/assets/icon.svg'

interface IProps {
  NoteForm: React.ReactNode
  Preview: React.ReactNode
  History: React.ReactNode
}

/** 左栏表单最小宽度（px）：再窄下去模型/风格、上传区就会被挤成一团 */
const LEFT_MIN_WIDTH = 280

/** 小屏断点：<1024px 时三栏会互相挤压，改成单栏 + 分段切换 */
const DESKTOP_QUERY = '(min-width: 1024px)'

const useIsDesktop = () => {
  const [isDesktop, setIsDesktop] = useState(
    () => typeof window !== 'undefined' && window.matchMedia(DESKTOP_QUERY).matches,
  )
  useEffect(() => {
    const mql = window.matchMedia(DESKTOP_QUERY)
    const onChange = () => setIsDesktop(mql.matches)
    mql.addEventListener('change', onChange)
    return () => mql.removeEventListener('change', onChange)
  }, [])
  return isDesktop
}

const HomeLayout: FC<IProps> = ({ NoteForm, Preview, History }) => {
  const [, setShowSettings] = useState(false)
  const [isLeftCollapsed, setIsLeftCollapsed] = useState(false)
  const [isMiddleCollapsed, setIsMiddleCollapsed] = useState(false)
  const leftPanelRef = useRef<ImperativePanelHandle>(null)
  const middlePanelRef = useRef<ImperativePanelHandle>(null)
  const isDesktop = useIsDesktop()
  const [mobileTab, setMobileTab] = useState<'form' | 'note' | 'history'>('form')

  // 任务开始 / 失败 / 完成时自动切到结果区：小屏上用户不用自己找「笔记」标签
  useEffect(() => {
    const showPreview = () => setMobileTab('note')
    window.addEventListener(EVENTS.showPreview, showPreview)
    return () => window.removeEventListener(EVENTS.showPreview, showPreview)
  }, [])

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
  const LAYOUT_KEY = STORAGE_KEYS.homeLayout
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

  // 小屏（<1024px）：三栏会互相挤压，改成单栏 + 分段切换，内容不再被裁掉
  if (!isDesktop) {
    const tabs = [
      { key: 'form' as const, label: '输入', icon: <Sparkles className="h-3.5 w-3.5" /> },
      { key: 'note' as const, label: '笔记', icon: null },
      { key: 'history' as const, label: '历史', icon: <HistoryIcon className="h-3.5 w-3.5" /> },
    ]
    return (
      <div className="bg-background text-foreground flex h-full min-h-0 flex-col overflow-hidden">
        <header className="flex h-12 shrink-0 items-center justify-between gap-2 border-b border-border px-3">
          <div className="flex min-w-0 items-center gap-2">
            <div className="flex h-7 w-7 shrink-0 items-center justify-center overflow-hidden rounded-xl">
              <img src={logo} alt="logo" className="h-full w-full object-contain" />
            </div>
            <span className="truncate text-base font-bold text-gray-800 dark:text-gray-100">Pageboy</span>
          </div>
          <div className="flex shrink-0 items-center gap-1">
            {/* 移动端也要能直达工作台，不再依赖宽屏侧栏 */}
            <ViewSwitch />
            <ThemeToggle />
            <Link
              to="/settings"
              aria-label="打开全局配置"
              className="text-muted-foreground hover:text-primary hover:bg-accent rounded p-1"
            >
              <SlidersHorizontal className="h-4 w-4" />
            </Link>
          </div>
        </header>

        <div
          role="tablist"
          aria-label="生成页分区"
          className="bg-background flex shrink-0 gap-1 border-b border-border px-2 py-1.5"
        >
          {tabs.map(tab => (
            <button
              key={tab.key}
              type="button"
              role="tab"
              aria-selected={mobileTab === tab.key}
              onClick={() => setMobileTab(tab.key)}
              className={cn(
                'flex flex-1 items-center justify-center gap-1 rounded-md px-2 py-1.5 text-xs transition-colors',
                mobileTab === tab.key
                  ? 'bg-primary-light text-primary font-medium'
                  : 'text-muted-foreground hover:bg-accent',
              )}
            >
              {tab.icon}
              {tab.label}
            </button>
          ))}
        </div>

        <div className="min-h-0 flex-1 overflow-hidden">
          {mobileTab === 'form' && (
            <div className="flex h-full min-h-0 flex-col">
              <DeviceStatusStrip />
              <div className="min-h-0 flex-1">{NoteForm}</div>
            </div>
          )}
          {mobileTab === 'note' && (
            <main className="bg-background flex h-full min-h-0 flex-col overflow-hidden p-3 pb-16">
              {Preview}
            </main>
          )}
          {mobileTab === 'history' && (
            <div className="flex h-full min-h-0 flex-col">{History}</div>
          )}
        </div>
      </div>
    )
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
                <div className="truncate text-xl font-bold text-gray-800 dark:text-gray-100">Pageboy</div>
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
            {/* 生成 / 工作台双入口：桌面端从这里一键切到工作台 */}
            <div className="border-b border-border px-3 pb-2.5">
              <ViewSwitch className="w-full" />
            </div>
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
              <span className="text-sm font-medium text-gray-600 dark:text-gray-300">本地历史</span>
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
            {/* 历史列表自己单层滚动：去掉固定视口高度，避免和外层滚动条互相抢 */}
            <div className="flex min-h-0 flex-1 flex-col overflow-hidden">{History}</div>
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
