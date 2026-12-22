import { Link, useLocation } from 'react-router-dom'
import { LayoutDashboard, Sparkles } from 'lucide-react'
import { cn } from '@/lib/utils'

/**
 * 「生成 / 工作台」双入口切换。
 *
 * 两套界面各自保留：`/` 是生成页，`/inbox`（及队列 / 笔记库 / 简报）属于工作台外壳。
 * 两个入口始终同时出现、当前所在的一侧高亮，避免「进了工作台就找不到生成页」。
 */

/** 工作台外壳内的路径前缀：用于判断当前高亮哪一项 */
const WORKBENCH_PREFIXES = ['/inbox', '/queue', '/library', '/briefing']

const isWorkbenchPath = (pathname: string) =>
  WORKBENCH_PREFIXES.some(prefix => pathname === prefix || pathname.startsWith(`${prefix}/`))

const ITEMS = [
  { key: 'generate', label: '生成', to: '/', icon: Sparkles },
  { key: 'workbench', label: '工作台', to: '/inbox', icon: LayoutDashboard },
] as const

interface ViewSwitchProps {
  className?: string
}

export const ViewSwitch = ({ className }: ViewSwitchProps) => {
  const { pathname } = useLocation()
  // 生成页就是 /；工作台是 /inbox 及其子页面。设置 / 引导 / 404 不属于两者，都不高亮。
  const onGenerate = pathname === '/'
  const onWorkbench = isWorkbenchPath(pathname)

  return (
    <nav
      aria-label="生成与工作台切换"
      className={cn('bg-muted inline-flex shrink-0 items-center rounded-lg p-0.5', className)}
    >
      {ITEMS.map(item => {
        const active = item.key === 'workbench' ? onWorkbench : onGenerate
        const Icon = item.icon
        return (
          <Link
            key={item.key}
            to={item.to}
            aria-current={active ? 'page' : undefined}
            className={cn(
              'flex flex-1 items-center justify-center gap-1 rounded-md px-2.5 py-1 text-xs font-medium whitespace-nowrap transition-colors',
              active
                ? 'bg-background text-foreground shadow-xs'
                : 'text-muted-foreground hover:text-foreground',
            )}
          >
            <Icon className="h-3.5 w-3.5" />
            {item.label}
          </Link>
        )
      })}
    </nav>
  )
}

export default ViewSwitch
