import { useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { Outlet, useLocation } from 'react-router-dom'
import { Menu as MenuIcon, X } from 'lucide-react'
import { ThemeToggle } from '@/components/ThemeToggle'
import ViewSwitch from '@/components/ViewSwitch'
import logo from '@/assets/icon.svg'

interface ISettingLayoutProps {
  Menu: ReactNode
}

const SettingLayout = ({ Menu }: ISettingLayoutProps) => {
  const { pathname } = useLocation()
  const [menuOpen, setMenuOpen] = useState(false)

  // 选完菜单项后收起抽屉，避免菜单压在内容页上
  useEffect(() => {
    setMenuOpen(false)
  }, [pathname])

  return (
    // <1024px 不再固定 300px 左栏：改成顶栏 + 可展开菜单，右栏占满宽度不被裁切。
    <div className="bg-muted flex h-full w-full flex-col overflow-hidden lg:flex-row">
      {/* 移动端 / 平板顶栏 */}
      <header className="bg-background flex h-14 shrink-0 items-center gap-2 border-b border-border px-3 lg:hidden">
        <div className="flex min-w-0 items-center gap-2">
          <div className="flex h-8 w-8 shrink-0 items-center justify-center overflow-hidden rounded-xl">
            <img src={logo} alt="logo" className="h-full w-full object-contain" />
          </div>
          <span className="truncate text-base font-bold text-gray-800 dark:text-gray-100">BiliNote</span>
        </div>
        <div className="ml-auto flex shrink-0 items-center gap-1">
          <ViewSwitch />
          <ThemeToggle />
          <button
            type="button"
            onClick={() => setMenuOpen(open => !open)}
            aria-expanded={menuOpen}
            aria-controls="settings-menu"
            className="text-muted-foreground hover:text-primary hover:bg-accent flex items-center gap-1 rounded px-1.5 py-1 text-xs"
          >
            {menuOpen ? <X className="h-4 w-4" /> : <MenuIcon className="h-4 w-4" />}
            菜单
          </button>
        </div>
      </header>

      {/* 移动端菜单下拉：内容区独占整宽 */}
      {menuOpen && (
        <div
          id="settings-menu"
          className="bg-background max-h-[70vh] shrink-0 overflow-y-auto border-b border-border p-4 lg:hidden"
        >
          {Menu}
        </div>
      )}

      {/* 桌面左侧栏（≥1024px） */}
      <aside className="bg-background hidden h-full w-[300px] shrink-0 flex-col border-r border-border lg:flex">
        <header className="flex h-16 items-center justify-between px-6">
          <div className="flex items-center gap-2">
            <div className="flex h-10 w-10 items-center justify-center overflow-hidden rounded-2xl">
              <img src={logo} alt="logo" className="h-full w-full object-contain" />
            </div>
            <div className="text-2xl font-bold text-gray-800 dark:text-gray-100">BiliNote</div>
          </div>
          <div className="flex items-center gap-1">
            <ThemeToggle />
          </div>
        </header>

        <div className="min-h-0 flex-1 overflow-y-auto p-4">
          <ViewSwitch className="mb-4 w-full" />
          {Menu}
        </div>
      </aside>

      {/* 右侧内容：唯一滚动容器 */}
      <main className="min-h-0 min-w-0 flex-1 overflow-y-auto bg-background">
        <Outlet />
      </main>
    </div>
  )
}
export default SettingLayout
