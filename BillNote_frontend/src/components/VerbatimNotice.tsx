import { FC, useState } from 'react'
import { AlertTriangle, ChevronDown, ChevronUp, Info, XCircle } from 'lucide-react'
import { cn } from '@/lib/utils'
import { describeVerbatim } from '@/lib/verbatim'
import type { VerbatimNote } from '@/types/workspace'

const TONE_STYLE = {
  info: 'border-border bg-muted/40 text-muted-foreground',
  warning:
    'border-amber-200 bg-amber-50/70 text-amber-800 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-200',
  error:
    'border-red-200 bg-red-50/70 text-red-800 dark:border-red-900 dark:bg-red-950/30 dark:text-red-200',
} as const

const TONE_ICON = {
  info: Info,
  warning: AlertTriangle,
  error: XCircle,
} as const

/**
 * 书面原文的状态提示条：失败原因（错误码 + 可折叠原始异常）、
 * 部分降级说明、skipped 原因、以及质量告警的展开入口。
 * 生成页与笔记库详情页共用，没内容可讲时整块不渲染。
 */
const VerbatimNotice: FC<{ verbatim?: VerbatimNote | null; className?: string }> = ({
  verbatim,
  className,
}) => {
  const [open, setOpen] = useState(false)
  const view = describeVerbatim(verbatim)
  if (!view) return null

  const Icon = TONE_ICON[view.tone]
  const expanded = view.expanded?.filter(Boolean) || []

  return (
    <div className={cn('shrink-0 border-b px-3 py-2 text-xs sm:px-4', TONE_STYLE[view.tone], className)}>
      <div className="flex items-start gap-2">
        <Icon className="mt-0.5 h-3.5 w-3.5 shrink-0" />
        <div className="min-w-0 flex-1">
          <p className="font-medium">{view.title}</p>
          {view.detail && <p className="mt-0.5 break-words opacity-90">{view.detail}</p>}
        </div>
        {expanded.length > 0 && (
          <button
            type="button"
            onClick={() => setOpen(value => !value)}
            className="inline-flex shrink-0 items-center gap-0.5 rounded px-1 py-0.5 text-[11px] opacity-80 hover:opacity-100"
            aria-expanded={open}
          >
            {open ? '收起' : '查看详情'}
            {open ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
          </button>
        )}
      </div>
      {open && expanded.length > 0 && (
        <ul className="mt-1.5 max-h-48 space-y-1 overflow-y-auto pl-5">
          {expanded.map((item, index) => (
            <li key={`${index}-${item.slice(0, 12)}`} className="font-mono text-[11px] leading-relaxed break-words opacity-90">
              {item}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

export default VerbatimNotice
