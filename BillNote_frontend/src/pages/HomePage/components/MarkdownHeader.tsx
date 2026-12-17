'use client'

import { useEffect, useState } from 'react'
import {
  BrainCircuit,
  CalendarClock,
  Clock3,
  Copy,
  Download,
  FileText,
  LibraryBig,
  ListTree,
  Loader2,
  MessageSquare,
} from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Select, SelectContent, SelectItem, SelectTrigger } from '@/components/ui/select'
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip'
import { cn } from '@/lib/utils'
import { formatDateTime, formatDuration, platformClass, platformLabel, statusClass, taskGroup } from '@/lib/workspace'
import { statusText } from '@/lib/taskPhases'
import {
  mediaTypeLabel,
  noteDepthLabel,
  noteStyleTypeLabel,
  noteStyles,
  resolveNoteStyleMeta,
} from '@/constant/note.ts'

interface VersionNote {
  ver_id: string
  model_name?: string
  style?: string
  note_style_type?: string
  note_depth?: string
  created_at?: string
}

interface NoteHeaderProps {
  currentTask?: {
    markdown: VersionNote[] | string
  }
  isMultiVersion: boolean
  currentVerId: string
  setCurrentVerId: (id: string) => void
  modelName: string
  /** 笔记类型 / 深度（P1）；旧任务用 legacyStyle 折算 */
  noteStyleType?: string
  noteDepth?: string
  legacyStyle?: string
  /** 内容形态：video / images / audio，缺省不展示 */
  mediaType?: string
  /** 来源平台与时长：集中放在顶部信息条 */
  platform?: string
  duration?: number
  /** 任务状态：与工作台共用 statusText / statusClass 文案与配色 */
  status?: string
  viewMode: string
  setViewMode: (mode: string) => void
  onCopy: () => void
  onDownload: () => void
  createAt?: string | Date
  setShowTranscribe: (show: boolean) => void
  hasTranscript?: boolean
  showChat?: false | 'half' | 'full'
  setShowChat?: (mode: false | 'half' | 'full') => void
  /** 目录按钮：只在没有常驻侧栏时出现（移动端 / 窄容器） */
  showTocButton?: boolean
  onOpenToc?: () => void
  onAddToKnowledge?: () => void
  addingToKnowledge?: boolean
}

const MetaChip = ({
  icon,
  children,
  className,
}: {
  icon?: React.ReactNode
  children: React.ReactNode
  className?: string
}) => (
  <span
    className={cn(
      'inline-flex shrink-0 items-center gap-1 rounded-md px-1.5 py-0.5 text-[11px] font-medium',
      className || 'bg-muted text-muted-foreground',
    )}
  >
    {icon}
    {children}
  </span>
)

export function MarkdownHeader({
  currentTask,
  isMultiVersion,
  currentVerId,
  setCurrentVerId,
  modelName,
  noteStyleType,
  noteDepth,
  legacyStyle,
  mediaType,
  platform,
  duration,
  status,
  viewMode,
  setViewMode,
  onCopy,
  onDownload,
  createAt,
  showTranscribe,
  setShowTranscribe,
  hasTranscript = true,
  showChat,
  setShowChat,
  showTocButton,
  onOpenToc,
  onAddToKnowledge,
  addingToKnowledge,
}: NoteHeaderProps) {
  const [copied, setCopied] = useState(false)

  useEffect(() => {
    if (!copied) return
    const timer = setTimeout(() => setCopied(false), 2000)
    return () => clearTimeout(timer)
  }, [copied])

  const handleCopy = () => {
    onCopy()
    setCopied(true)
  }

  const noteStyleMeta = resolveNoteStyleMeta({
    note_style_type: noteStyleType,
    note_depth: noteDepth,
    style: legacyStyle,
  })

  const styleText = noteStyleMeta.explicit
    ? [noteStyleTypeLabel(noteStyleMeta.noteStyleType), noteDepthLabel(noteStyleMeta.noteDepth)]
        .filter(Boolean)
        .join(' · ')
    : noteStyles.find(item => item.value === legacyStyle)?.label || ''

  const versionIndex = Array.isArray(currentTask?.markdown)
    ? currentTask.markdown.findIndex(v => v.ver_id === currentVerId)
    : -1
  const durationText = formatDuration(duration)
  const createdText = formatDateTime(typeof createAt === 'string' ? createAt : createAt?.toISOString())
  const statusTextValue = status ? statusText(status) : ''
  const group = status ? taskGroup(status) : 'success'

  const actionButtonClass = 'h-8 shrink-0 gap-1 px-2 text-xs'
  const actionLabelClass = 'hidden sm:inline'

  return (
    <header className="sticky top-0 z-20 shrink-0 border-b border-border bg-background/95 backdrop-blur-sm">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1.5 px-3 py-2 sm:px-4">
        {isMultiVersion && (
          <Select value={currentVerId} onValueChange={setCurrentVerId}>
            <SelectTrigger className="h-7 w-[116px] text-xs">
              <span>{versionIndex >= 0 ? `版本 ${versionIndex + 1}` : '历史版本'}</span>
            </SelectTrigger>
            <SelectContent>
              {(currentTask?.markdown || []).map((v, idx) => (
                <SelectItem key={v.ver_id} value={v.ver_id}>
                  {`版本 ${idx + 1} · ${formatDateTime(v.created_at)}`}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        )}

        {statusTextValue && (
          <span
            className={cn(
              'inline-flex shrink-0 items-center rounded-md px-1.5 py-0.5 text-[11px] font-medium',
              statusClass(group),
            )}
          >
            {statusTextValue}
          </span>
        )}

        {modelName && (
          <MetaChip className="bg-muted/60 text-muted-foreground hidden max-w-[160px] truncate sm:inline-flex">
            {modelName}
          </MetaChip>
        )}

        {styleText && (
          <MetaChip icon={<FileText className="h-3 w-3" />}>{styleText}</MetaChip>
        )}

        {mediaTypeLabel(mediaType) && (
          <MetaChip className="bg-muted text-muted-foreground hidden sm:inline-flex">
            {mediaTypeLabel(mediaType)}
          </MetaChip>
        )}

        {platform && (
          <MetaChip className={platformClass(platform)}>{platformLabel(platform)}</MetaChip>
        )}

        {durationText && (
          <MetaChip icon={<Clock3 className="h-3 w-3" />} className="bg-muted/60 text-muted-foreground">
            {durationText}
          </MetaChip>
        )}

        {createdText && (
          <span className="text-muted-foreground inline-flex shrink-0 items-center gap-1 text-[11px]">
            <CalendarClock className="h-3 w-3" />
            {createdText}
          </span>
        )}

        {/* 小屏单独一行并允许横向滑动，保证每个操作都点得到 */}
        <div className="flex w-full items-center gap-1 overflow-x-auto pb-0.5 sm:ml-auto sm:w-auto sm:overflow-visible sm:pb-0">
          {showTocButton && onOpenToc && (
            <Button variant="ghost" size="sm" className={actionButtonClass} onClick={onOpenToc} title="打开目录">
              <ListTree className="h-4 w-4" />
              <span>目录</span>
            </Button>
          )}

          <TooltipProvider>
            <Tooltip>
              <TooltipTrigger asChild>
                <Button
                  onClick={() => setViewMode(viewMode === 'preview' ? 'map' : 'preview')}
                  variant={viewMode === 'map' ? 'default' : 'ghost'}
                  size="sm"
                  className={actionButtonClass}
                >
                  <BrainCircuit className="h-4 w-4" />
                  <span className={actionLabelClass}>{viewMode === 'preview' ? '思维导图' : '正文'}</span>
                </Button>
              </TooltipTrigger>
              <TooltipContent>切换思维导图</TooltipContent>
            </Tooltip>
          </TooltipProvider>

          <TooltipProvider>
            <Tooltip>
              <TooltipTrigger asChild>
                <Button onClick={handleCopy} variant="ghost" size="sm" className={actionButtonClass}>
                  <Copy className="h-4 w-4" />
                  <span className={actionLabelClass}>{copied ? '已复制' : '复制 Markdown'}</span>
                </Button>
              </TooltipTrigger>
              <TooltipContent>复制 Markdown 原文</TooltipContent>
            </Tooltip>
          </TooltipProvider>

          <TooltipProvider>
            <Tooltip>
              <TooltipTrigger asChild>
                <Button onClick={onDownload} variant="ghost" size="sm" className={actionButtonClass}>
                  <Download className="h-4 w-4" />
                  <span className={actionLabelClass}>导出 .md</span>
                </Button>
              </TooltipTrigger>
              <TooltipContent>下载为 Markdown 文件</TooltipContent>
            </Tooltip>
          </TooltipProvider>

          {onAddToKnowledge && (
            <TooltipProvider>
              <Tooltip>
                <TooltipTrigger asChild>
                  <Button
                    onClick={onAddToKnowledge}
                    variant="ghost"
                    size="sm"
                    className={actionButtonClass}
                    disabled={addingToKnowledge}
                  >
                    {addingToKnowledge ? (
                      <Loader2 className="h-4 w-4 animate-spin" />
                    ) : (
                      <LibraryBig className="h-4 w-4" />
                    )}
                    <span className={actionLabelClass}>{addingToKnowledge ? '加入中…' : '加入知识库'}</span>
                  </Button>
                </TooltipTrigger>
                <TooltipContent>导出到 Obsidian 知识库</TooltipContent>
              </Tooltip>
            </TooltipProvider>
          )}

          {hasTranscript && (
            <TooltipProvider>
              <Tooltip>
                <TooltipTrigger asChild>
                  <Button
                    onClick={() => setShowTranscribe(!showTranscribe)}
                    variant={showTranscribe ? 'default' : 'ghost'}
                    size="sm"
                    className={actionButtonClass}
                  >
                    <span className={actionLabelClass}>原文参照</span>
                    <span className="sm:hidden">原文</span>
                  </Button>
                </TooltipTrigger>
                <TooltipContent>对照转写原文</TooltipContent>
              </Tooltip>
            </TooltipProvider>
          )}

          {setShowChat && (
            <TooltipProvider>
              <Tooltip>
                <TooltipTrigger asChild>
                  <Button
                    onClick={() => setShowChat(showChat ? false : 'half')}
                    variant={showChat ? 'default' : 'ghost'}
                    size="sm"
                    className={actionButtonClass}
                  >
                    <MessageSquare className="h-4 w-4" />
                    <span className={actionLabelClass}>AI 问答</span>
                  </Button>
                </TooltipTrigger>
                <TooltipContent>基于笔记内容的 AI 问答</TooltipContent>
              </Tooltip>
            </TooltipProvider>
          )}
        </div>
      </div>
    </header>
  )
}
