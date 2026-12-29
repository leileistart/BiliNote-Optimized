import { FC } from 'react'
import { Link, NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom'
import { Settings } from 'lucide-react'
import { ThemeToggle } from '@/components/ThemeToggle'

/**
 * 书童 · 应用骨架（顶栏 + 内容区）。
 *
 * 按 handoff 1.4：一级导航只有三项 —— 读（生成页）/ 笔记库 / 设置。
 * 进行中与失败任务统一收在生成页「贴边状态条」，处理队列在 /queue；
 * 撤掉全局右下任务坞与顶部重复状态条，避免状态条 + 任务坞 + 失败行三层重复。
 */

const NAV_ITEMS = [
  { to: '/inbox', label: '读' },
  { to: '/library', label: '笔记库' },
  { to: '/settings', label: '设置' },
] as const

const AppShell: FC = () => {
  const navigate = useNavigate()
  const { pathname } = useLocation()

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

      <main className="pb-main">
        <Outlet />
      </main>
    </div>
  )
}

export default AppShell
