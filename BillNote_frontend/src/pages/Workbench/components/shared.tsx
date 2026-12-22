import { FC, ReactNode } from 'react'
import { AlertCircle, Loader2 } from 'lucide-react'
import { cn } from '@/lib/utils'
import { Badge } from '@/components/ui/badge'
import type { TaskStatusGroup } from '@/types/workspace'
import { platformClass, platformLabel, statusClass, statusLabel } from '@/lib/workspace'

export const PageShell: FC<{
  title: string
  description?: string
  actions?: ReactNode
  children: ReactNode
}> = ({ title, description, actions, children }) => (
  <div className="flex h-full flex-col overflow-hidden">
    <div className="flex flex-wrap items-end justify-between gap-2 border-b border-border px-4 py-3 sm:px-6">
      <div>
        <h1 className="text-xl font-semibold">{title}</h1>
        {description && <p className="text-muted-foreground mt-0.5 text-xs">{description}</p>}
      </div>
      {actions && <div className="flex items-center gap-2">{actions}</div>}
    </div>
    {/* 底部留白：右下角任务坞是悬浮的，别把最后一行按钮压在下面 */}
    <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4 pb-20 sm:px-6 sm:pb-8">{children}</div>
  </div>
)

export const PlatformBadge: FC<{ platform?: string }> = ({ platform }) => (
  <span
    className={cn(
      'inline-flex items-center rounded px-1.5 py-0.5 text-[11px] font-medium',
      platformClass(platform),
    )}
  >
    {platformLabel(platform)}
  </span>
)

export const StatusBadge: FC<{ group: TaskStatusGroup; text?: string }> = ({ group, text }) => (
  <span
    className={cn(
      'inline-flex items-center rounded px-1.5 py-0.5 text-[11px] font-medium',
      statusClass(group),
    )}
  >
    {text || statusLabel(group)}
  </span>
)

export const ProgressBar: FC<{ value?: number | null; className?: string }> = ({
  value,
  className,
}) => {
  const hasValue = typeof value === 'number' && Number.isFinite(value)
  return (
    <div className={cn('bg-muted h-1.5 w-full overflow-hidden rounded-full', className)}>
      <div
        className={cn(
          'h-full rounded-full bg-blue-600 transition-all duration-500',
          !hasValue && 'w-1/3 animate-pulse',
        )}
        style={hasValue ? { width: `${Math.min(100, Math.max(0, value))}%` } : undefined}
      />
    </div>
  )
}

export const EmptyState: FC<{
  title: string
  description?: string
  action?: ReactNode
  icon?: ReactNode
}> = ({ title, description, action, icon }) => (
  <div className="flex flex-col items-center justify-center gap-2 rounded-lg border border-dashed border-border py-12 text-center">
    {icon && <div className="text-muted-foreground mb-1">{icon}</div>}
    <p className="text-sm font-medium">{title}</p>
    {description && <p className="text-muted-foreground max-w-md text-xs">{description}</p>}
    {action && <div className="mt-2">{action}</div>}
  </div>
)

export const LoadingBlock: FC<{ text?: string }> = ({ text = '加载中…' }) => (
  <div className="text-muted-foreground flex items-center justify-center gap-2 py-12 text-sm">
    <Loader2 className="h-4 w-4 animate-spin" />
    {text}
  </div>
)

export const ErrorBlock: FC<{ message: string; onRetry?: () => void }> = ({ message, onRetry }) => (
  <div className="flex flex-col items-center justify-center gap-2 rounded-lg border border-red-200 bg-red-50 py-10 text-center text-sm text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300">
    <AlertCircle className="h-5 w-5" />
    <p className="max-w-lg px-4">{message}</p>
    {onRetry && (
      <button className="mt-1 text-xs underline underline-offset-4" onClick={onRetry}>
        重新加载
      </button>
    )}
  </div>
)

export const SectionTitle: FC<{ title: string; count?: number; right?: ReactNode }> = ({
  title,
  count,
  right,
}) => (
  <div className="mb-2 flex items-center justify-between">
    <div className="flex items-center gap-2">
      <h2 className="text-sm font-medium">{title}</h2>
      {typeof count === 'number' && (
        <Badge variant="secondary" className="h-5 px-1.5 text-[10px] tabular-nums">
          {count}
        </Badge>
      )}
    </div>
    {right}
  </div>
)
