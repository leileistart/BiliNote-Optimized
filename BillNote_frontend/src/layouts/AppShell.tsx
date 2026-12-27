import { FC } from 'react'
import { Link, NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom'
import { Settings } from 'lucide-react'
import { ThemeToggle } from '@/components/ThemeToggle'
import TaskDock from '@/components/TaskDock'
import { useWorkspaceStore } from '@/store/workspaceStore'
import { isActiveGroup } from '@/lib/workspace'

/**
 * 书童 · 应用骨架（顶栏 + 任务状态条 + 内容区）。
 *
 * 按 handoff 1.4：一级导航只有三项 —— 读（生成页）/ 笔记库 / 设置。
 * 阅读页是二级页面，不占导航位，但链接可直达、刷新不丢。
 * 原来的「生成 / 工作台」双入口已收敛：生成能力只在「读」这一页。
 */

const NAV_ITEMS = [
  { to: '/inbox', label: '读' },
  { to: '/library', label: '笔记库' },
  { to: '/settings', label: '设置' },
] as const

const AppShell: FC = () => {
  const navigate = useNavigate()
  const { pathname } = useLocation()
  const tasks = useWorkspaceStore(state => state.tasks)

  const activeCount = tasks.filter(task => isActiveGroup(task.group)).length
  const failedCount = tasks.filter(task => task.group === 'failed').length
  const showTaskBar = activeCount > 0 || failedCount > 0

  // 阅读页（/library/:id）仍归属「笔记库」
  const isCurrent = (to: string) => {
    if (to === '/library') return pathname === '/library' || pathname.startsWith('/library/')
    if (to === '/settings') return pathname.startsWith('/settings')
    return pathname === to
  }

  return (
    <div className="pb-shell">
      <header className="pb-topbar">
        <Link to="/inbox" className="pb-brand" aria-label="书童 Pageboy">
          <span className="pb-brand-mark">书童</span>
          <span className="pb-brand-latin">Pageboy</span>
        </Link>

        <nav className="pb-nav" aria-label="主导航">
          {NAV_ITEMS.map(item => (
            <NavLink
              key={item.to}
              to={item.to}
              aria-current={isCurrent(item.to) ? 'page' : undefined}
            >
              {item.label}
            </NavLink>
          ))}
        </nav>

        <div className="pb-top-right">
          <ThemeToggle />
          <button
            type="button"
            className="pb-icon-btn"
            onClick={() => navigate('/settings')}
            title="设置"
            aria-label="设置"
          >
            <Settings className="h-4 w-4" />
          </button>
        </div>
      </header>

      {/* 任务状态条：进行中与失败不进笔记库，统一收在这里 */}
      {showTaskBar && (
        <div className="pb-taskbar">
          {activeCount > 0 && (
            <span className="flex items-center gap-2">
              <span className="pb-breathe" style={{ width: 5, height: 5, borderRadius: 999, background: 'var(--pb-accent)' }} />
              正在整理 {activeCount} 条
            </span>
          )}
          {failedCount > 0 && <span>需要处理 {failedCount} 条</span>}
          <button
            type="button"
            className="pb-btn pb-btn-quiet pb-btn-sm"
            onClick={() => navigate('/queue')}
          >
            打开任务
          </button>
        </div>
      )}

      <main className="pb-main">
        <Outlet />
      </main>
      <TaskDock />
    </div>
  )
}

export default AppShell
