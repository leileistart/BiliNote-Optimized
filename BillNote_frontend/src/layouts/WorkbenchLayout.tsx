import { FC, useMemo, useState } from 'react'
import { NavLink, Outlet, useNavigate } from 'react-router-dom'
import {
  Inbox,
  LibraryBig,
  ListChecks,
  Settings,
  Search,
  Sparkles,
  Tags,
  FolderOpen,
  MessagesSquare,
  ArrowUpRight,
  RefreshCw,
} from 'lucide-react'
import { ThemeToggle } from '@/components/ThemeToggle'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { cn } from '@/lib/utils'
import { useWorkspaceStore } from '@/store/workspaceStore'
import { isActiveGroup } from '@/lib/workspace'
import logo from '@/assets/icon.svg'

interface NavItem {
  label: string
  path: string
  icon: React.ReactNode
  badge?: number
}

const WorkbenchLayout: FC = () => {
  const navigate = useNavigate()
  const [keyword, setKeyword] = useState('')
  const tasks = useWorkspaceStore(state => state.tasks)
  const documentsTotal = useWorkspaceStore(state => state.documentsTotal)
  const serverAvailable = useWorkspaceStore(state => state.serverAvailable)
  const refreshTasks = useWorkspaceStore(state => state.refreshTasks)
  const refreshDocuments = useWorkspaceStore(state => state.refreshDocuments)

  const activeCount = useMemo(() => tasks.filter(task => isActiveGroup(task.group)).length, [tasks])

  const navItems: NavItem[] = [
    { label: '收件箱', path: '/inbox', icon: <Inbox className="h-4 w-4" /> },
    {
      label: '处理队列',
      path: '/queue',
      icon: <ListChecks className="h-4 w-4" />,
      badge: activeCount || undefined,
    },
    {
      label: '笔记库',
      path: '/library',
      icon: <LibraryBig className="h-4 w-4" />,
      badge: documentsTotal || undefined,
    },
    { label: '设置', path: '/settings', icon: <Settings className="h-4 w-4" /> },
  ]

  const submitSearch = () => {
    const value = keyword.trim()
    navigate(value ? `/library?keyword=${encodeURIComponent(value)}` : '/library')
  }

  const navLinkClass = ({ isActive }: { isActive: boolean }) =>
    cn(
      'flex items-center gap-3 rounded-lg px-3 py-2 text-sm transition-colors',
      isActive
        ? 'bg-primary-light text-primary font-medium'
        : 'text-muted-foreground hover:bg-accent hover:text-foreground',
    )

  return (
    <div className="bg-background flex h-full flex-col overflow-hidden">
      <div className="flex min-h-0 flex-1">
        {/* 左侧固定导航（桌面） */}
        <aside className="bg-background hidden w-56 shrink-0 flex-col border-r border-border md:flex">
          <div className="flex h-16 items-center gap-2 px-5">
            <div className="flex h-9 w-9 items-center justify-center overflow-hidden rounded-2xl">
              <img src={logo} alt="logo" className="h-full w-full object-contain" />
            </div>
            <div className="text-xl font-bold text-gray-800 dark:text-gray-100">BiliNote</div>
          </div>

          <nav className="flex-1 space-y-1 px-3 py-2">
            {navItems.map(item => (
              <NavLink key={item.path} to={item.path} className={navLinkClass}>
                {item.icon}
                <span className="flex-1">{item.label}</span>
                {item.badge ? (
                  <span className="bg-muted text-muted-foreground rounded-full px-1.5 py-0.5 text-[10px] tabular-nums">
                    {item.badge}
                  </span>
                ) : null}
              </NavLink>
            ))}

            <div className="text-muted-foreground px-3 pt-6 pb-1 text-[11px] font-medium tracking-wide uppercase">
              即将上线
            </div>
            {[
              { label: '标签', icon: <Tags className="h-4 w-4" /> },
              { label: '合集', icon: <FolderOpen className="h-4 w-4" /> },
              { label: '跨笔记问答', icon: <MessagesSquare className="h-4 w-4" /> },
            ].map(item => (
              <div
                key={item.label}
                title="本轮暂未开放"
                className="text-muted-foreground/60 flex cursor-not-allowed items-center gap-3 rounded-lg px-3 py-2 text-sm"
              >
                {item.icon}
                <span className="flex-1">{item.label}</span>
                <span className="text-[10px]">占位</span>
              </div>
            ))}
          </nav>

          <div className="border-t border-border p-3">
            <NavLink
              to="/"
              className="text-muted-foreground hover:bg-accent hover:text-foreground flex items-center gap-2 rounded-lg px-3 py-2 text-xs"
            >
              <Sparkles className="h-3.5 w-3.5" />
              经典生成页
              <ArrowUpRight className="ml-auto h-3.5 w-3.5" />
            </NavLink>
          </div>
        </aside>

        <div className="flex min-w-0 flex-1 flex-col">
          {/* 顶部栏：全局搜索 + 主题 + 设置 */}
          <header className="bg-background flex h-14 shrink-0 items-center gap-3 border-b border-border px-3 sm:px-4">
            <div className="flex items-center gap-2 md:hidden">
              <div className="flex h-8 w-8 items-center justify-center overflow-hidden rounded-xl">
                <img src={logo} alt="logo" className="h-full w-full object-contain" />
              </div>
              <span className="text-base font-bold">BiliNote</span>
            </div>

            <div className="relative flex min-w-0 flex-1 items-center md:max-w-xl">
              <Search className="text-muted-foreground pointer-events-none absolute left-3 h-4 w-4" />
              <Input
                value={keyword}
                onChange={e => setKeyword(e.target.value)}
                onKeyDown={e => {
                  if (e.key === 'Enter') submitSearch()
                }}
                placeholder="全局搜索笔记标题、摘要…"
                className="pl-9"
                aria-label="全局搜索"
              />
            </div>

            <div className="ml-auto flex shrink-0 items-center gap-1">
              <Button
                variant="ghost"
                size="sm"
                className="hidden h-8 px-2 text-xs sm:flex"
                onClick={() => navigate('/')}
              >
                <Sparkles className="h-4 w-4" />
                生成页
              </Button>
              <ThemeToggle />
              <Button
                variant="ghost"
                size="icon"
                className="h-8 w-8"
                onClick={() => navigate('/settings')}
                title="设置"
              >
                <Settings className="h-4 w-4" />
              </Button>
            </div>
          </header>

          {/* 移动端导航：横向单行 */}
          <nav className="bg-background flex shrink-0 items-center gap-1 overflow-x-auto border-b border-border px-2 py-1.5 md:hidden">
            {navItems.map(item => (
              <NavLink
                key={item.path}
                to={item.path}
                className={({ isActive }) =>
                  cn(
                    'flex shrink-0 items-center gap-1.5 rounded-md px-3 py-1.5 text-xs',
                    isActive
                      ? 'bg-primary-light text-primary font-medium'
                      : 'text-muted-foreground hover:bg-accent',
                  )
                }
              >
                {item.icon}
                {item.label}
              </NavLink>
            ))}
          </nav>

          {/* 服务端接口未就绪提示 */}
          {serverAvailable === false && (
            <div className="flex flex-wrap items-center gap-2 border-b border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-200">
              <span className="flex-1">
                后端工作台接口尚未合并（/api/tasks、/api/documents 返回 404），当前展示 IndexedDB
                缓存与旧版本地历史，写入操作会尝试回退到旧接口。
              </span>
              <Button
                size="sm"
                variant="outline"
                className="h-7 gap-1 px-2 text-xs"
                onClick={() => {
                  refreshTasks({ page: 1 })
                  refreshDocuments({ page: 1 })
                }}
              >
                <RefreshCw className="h-3.5 w-3.5" />
                重试
              </Button>
            </div>
          )}

          <main className="min-h-0 flex-1 overflow-hidden">
            <Outlet />
          </main>
        </div>
      </div>
    </div>
  )
}

export default WorkbenchLayout
