import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from '@/components/ui/tooltip.tsx'
import { Link, Outlet } from 'react-router-dom'
import { SlidersHorizontal } from 'lucide-react'
import React from 'react'
import { ThemeToggle } from '@/components/ThemeToggle'
import logo from '@/assets/icon.svg'

interface ISettingLayoutProps {
  Menu: React.ReactNode
}
const SettingLayout = ({ Menu }: ISettingLayoutProps) => {
  return (
    // h-full + min-h-0：设置页整体占满窗口；右侧 main 自己滚动。
    // 以前右侧是 h-screen + overflow-hidden，窗口不最大化时（如 1024×700）
    // 底部内容（large-v3-turbo 那一行）直接被裁掉且没有滚动条。
    <div className="bg-muted h-full w-full overflow-hidden">
      <div className="flex h-full min-h-0">
        {/* 左侧部分：Header + 表单 */}
        <aside className="bg-background flex h-full w-[300px] shrink-0 flex-col border-r border-border">
          {/* Header */}
          <header className="flex h-16 items-center justify-between px-6">
            <div className="flex items-center gap-2">
              <div className="flex h-10 w-10 items-center justify-center overflow-hidden rounded-2xl">
                <img src={logo} alt="logo" className="h-full w-full object-contain" />
              </div>
              <div className="text-2xl font-bold text-gray-800 dark:text-gray-100">BiliNote</div>
            </div>
            <div className="flex items-center gap-1">
              <ThemeToggle />
              <TooltipProvider>
                <Tooltip>
                  <TooltipTrigger>
                    <Link to={'/'}>
                      <SlidersHorizontal className="text-muted-foreground hover:text-primary cursor-pointer" />
                    </Link>
                  </TooltipTrigger>
                  <TooltipContent>
                    <span>返回首页</span>
                  </TooltipContent>
                </Tooltip>
              </TooltipProvider>
            </div>
          </header>

          {/* 表单内容 */}
          <div className="min-h-0 flex-1 overflow-y-auto p-4">
            {/*<NoteForm />*/}
            {Menu}
          </div>
        </aside>

        {/* 右侧预览区域：唯一滚动容器 */}
        <main className="min-h-0 min-w-0 flex-1 overflow-y-auto bg-background">
          <Outlet />
        </main>
      </div>
    </div>
  )
}
export default SettingLayout
