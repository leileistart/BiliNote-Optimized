import { FC, useEffect, useRef } from 'react'
import { ListTree, X } from 'lucide-react'
import { cn } from '@/lib/utils'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'

export interface TocItem {
  id: string
  text: string
  level: number
}

interface TocListProps {
  items: TocItem[]
  activeId: string
  onSelect: (id: string) => void
}

const TocList: FC<TocListProps> = ({ items, activeId, onSelect }) => {
  const itemRefs = useRef<Record<string, HTMLButtonElement | null>>({})

  // 当前章节始终留在目录可视范围内，长目录滚动时不会「高亮跑丢」
  useEffect(() => {
    if (!activeId) return
    itemRefs.current[activeId]?.scrollIntoView({ block: 'nearest' })
  }, [activeId])

  return (
    <nav aria-label="笔记目录" className="flex flex-col gap-0.5">
      {items.map(item => {
        const active = item.id === activeId
        return (
          <button
            key={item.id}
            ref={node => {
              itemRefs.current[item.id] = node
            }}
            type="button"
            onClick={() => onSelect(item.id)}
            aria-current={active ? 'location' : undefined}
            className={cn(
              'rounded-r-md border-l-2 py-1.5 pr-2 text-left text-xs leading-5 transition-colors',
              item.level >= 3 ? 'pl-5' : 'pl-3',
              active
                ? 'border-primary bg-primary-light/70 text-primary font-medium dark:bg-primary/15'
                : 'text-muted-foreground hover:border-border hover:bg-accent/60 hover:text-foreground border-transparent',
            )}
          >
            <span className="line-clamp-2">{item.text}</span>
          </button>
        )
      })}
    </nav>
  )
}

/** 桌面 / 平板宽屏的右侧常驻目录。 */
export const NoteTocAside: FC<TocListProps> = props => (
  <aside className="flex w-52 shrink-0 flex-col border-l border-border">
    <div className="text-muted-foreground flex h-10 shrink-0 items-center gap-1.5 border-b border-border px-3 text-[11px] font-medium tracking-wide">
      <ListTree className="h-3.5 w-3.5" />
      目录
      <span className="text-muted-foreground/60 ml-auto tabular-nums">{props.items.length}</span>
    </div>
    <div className="min-h-0 flex-1 overflow-y-auto px-2 py-2">
      <TocList {...props} />
    </div>
  </aside>
)

interface TocDrawerProps extends TocListProps {
  open: boolean
  onOpenChange: (open: boolean) => void
}

/** 移动端目录抽屉：从底部弹出，不挤占正文。 */
export const NoteTocDrawer: FC<TocDrawerProps> = ({ open, onOpenChange, ...listProps }) => (
  <Dialog open={open} onOpenChange={onOpenChange}>
    <DialogContent
      showCloseButton={false}
      className="top-auto bottom-0 left-0 max-h-[72vh] w-full max-w-none translate-x-0 translate-y-0 gap-0 rounded-t-2xl rounded-b-none border-border p-0 sm:max-w-none"
    >
      <div className="flex h-12 shrink-0 items-center gap-2 border-b border-border px-4">
        <ListTree className="text-muted-foreground h-4 w-4" />
        <DialogTitle className="text-sm font-medium">目录</DialogTitle>
        <DialogDescription className="sr-only">按章节跳转到笔记正文</DialogDescription>
        <button
          type="button"
          onClick={() => onOpenChange(false)}
          className="text-muted-foreground hover:text-foreground ml-auto rounded p-1"
          aria-label="关闭目录"
        >
          <X className="h-4 w-4" />
        </button>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto px-3 py-2 pb-6">
        <TocList
          {...listProps}
          onSelect={id => {
            listProps.onSelect(id)
            onOpenChange(false)
          }}
        />
      </div>
    </DialogContent>
  </Dialog>
)
