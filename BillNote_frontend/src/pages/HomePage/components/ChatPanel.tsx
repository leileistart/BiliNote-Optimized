import { useState, useEffect, useCallback, useMemo } from 'react'
import { Bubble, Sender } from '@ant-design/x'
import { ConfigProvider, theme as antdTheme } from 'antd'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Loader2, Trash2, ChevronDown, ChevronUp, BookOpen, UserRound, Bot, Maximize2, Minimize2 } from 'lucide-react'
import { toast } from 'react-hot-toast'
import { useChatStore } from '@/store/chatStore'
import { useTaskStore } from '@/store/taskStore'
import { useIsDark } from '@/hooks/useTheme'
import { createMarkdownComponents } from '@/pages/HomePage/components/note-reading/markdown'
import { askQuestion, getChatStatus, indexTask, type ChatSource, type IndexStatus } from '@/services/chat'

type ChatMode = 'half' | 'full'

/** 与阅读页一致：图片 / 时间戳等静态资源走后端根地址 */
const BASE_URL = (String(import.meta.env.VITE_API_BASE_URL || '').replace('/api', '') || '').replace(
  /\/$/,
  '',
)

interface ChatPanelProps {
  taskId: string
  mode: ChatMode
  onModeChange: (mode: ChatMode) => void
  /** 笔记库详情页没有生成任务上下文时，由外部直接传入模型配置 */
  providerId?: string
  modelName?: string
}

function SourceBadges({ sources }: { sources: ChatSource[] }) {
  const [expanded, setExpanded] = useState(false)

  if (!sources || sources.length === 0) return null

  return (
    <div className="mt-1.5">
      <button
        onClick={() => setExpanded(!expanded)}
        className="text-muted-foreground hover:text-foreground flex items-center gap-1 text-xs"
      >
        <BookOpen className="h-3 w-3" />
        <span>引用来源 ({sources.length})</span>
        {expanded ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
      </button>
      {expanded && (
        <div className="mt-1 flex flex-wrap gap-1">
          {sources.map((s, i) => (
            <Badge key={i} variant="outline" className="text-xs font-normal">
              {s.source_type === 'markdown'
                ? s.section_title || '笔记'
                : `${(s.start_time ?? 0).toFixed(0)}s ~ ${(s.end_time ?? 0).toFixed(0)}s`}
            </Badge>
          ))}
        </div>
      )}
    </div>
  )
}

export default function ChatPanel({ taskId, mode, onModeChange, providerId, modelName }: ChatPanelProps) {
  const [input, setInput] = useState('')
  const [loading, setLoading] = useState(false)
  const [indexStatus, setIndexStatus] = useState<IndexStatus | null>(null)

  const dark = useIsDark()
  // 问答正文与阅读页共用同一套 Markdown 组件（代码块、引用、列表、链接）
  const markdownComponents = useMemo(
    () => createMarkdownComponents({ baseUrl: BASE_URL, dark }),
    [dark],
  )

  const messages = useChatStore(state => state.chatHistory[taskId]) ?? []
  const addMessage = useChatStore(state => state.addMessage)
  const clearChat = useChatStore(state => state.clearChat)

  const currentTaskId = useTaskStore(state => state.currentTaskId)
  const tasks = useTaskStore(state => state.tasks)
  const currentTask = useMemo(
    () => tasks.find(t => t.id === currentTaskId) ?? null,
    [tasks, currentTaskId],
  )

  // 检查索引状态，未索引时自动触发，indexing 时轮询
  useEffect(() => {
    if (!taskId) return
    let cancelled = false
    let timer: ReturnType<typeof setTimeout> | null = null

    const poll = async () => {
      try {
        const res = await getChatStatus(taskId)
        if (cancelled) return
        setIndexStatus(res.status)

        if (res.status === 'idle') {
          // 未索引，触发后台索引
          await indexTask(taskId)
          if (!cancelled) setIndexStatus('indexing')
        }

        // indexing 状态持续轮询
        if (res.status === 'indexing' || res.status === 'idle') {
          timer = setTimeout(poll, 2000)
        }
      } catch {
        if (!cancelled) setIndexStatus('failed')
      }
    }

    poll()
    return () => {
      cancelled = true
      if (timer) clearTimeout(timer)
    }
  }, [taskId])

  const handleSend = useCallback(
    async (value: string) => {
      const question = value.trim()
      if (!question || loading) return

      const activeProviderId = providerId || currentTask?.formData?.provider_id
      const activeModelName = modelName || currentTask?.formData?.model_name
      if (!activeProviderId || !activeModelName) {
        toast.error('无法获取模型配置，请确认任务已完成')
        return
      }

      addMessage(taskId, { role: 'user', content: question })
      setInput('')
      setLoading(true)

      try {
        const history = messages.map(m => ({ role: m.role, content: m.content }))
        const res = await askQuestion({
          task_id: taskId,
          question,
          history,
          provider_id: activeProviderId,
          model_name: activeModelName,
        })
        addMessage(taskId, {
          role: 'assistant',
          content: res.answer,
          sources: res.sources,
        })
      } catch {
        toast.error('问答请求失败')
      } finally {
        setLoading(false)
      }
    },
    [loading, taskId, currentTask, messages, addMessage, providerId, modelName],
  )

  // 转换为 Bubble.List 的数据格式
  const bubbleItems = useMemo(() => {
    const items = messages.map((msg, i) => ({
      key: `msg-${i}`,
      role: msg.role === 'user' ? ('user' as const) : ('ai' as const),
      content: msg.content,
      footer:
        msg.role === 'assistant' && msg.sources ? (
          <SourceBadges sources={msg.sources} />
        ) : undefined,
    }))

    if (loading) {
      items.push({
        key: 'loading',
        role: 'ai' as const,
        content: '思考中...',
        loading: true,
      } as any)
    }

    return items
  }, [messages, loading])

  // Bubble 角色配置：气泡颜色只用主题语义变量，暗色下不依赖 antd 默认浅色底
  const roles = useMemo(
    () => ({
      user: {
        placement: 'end' as const,
        avatar: (
          <div className="bg-primary text-primary-foreground flex h-7 w-7 items-center justify-center rounded-full">
            <UserRound className="h-4 w-4" />
          </div>
        ),
        variant: 'filled' as const,
        styles: {
          content: { background: 'var(--primary)', color: 'var(--primary-foreground)' },
        },
      },
      ai: {
        placement: 'start' as const,
        avatar: (
          <div className="bg-muted text-foreground border-border flex h-7 w-7 items-center justify-center rounded-full border">
            <Bot className="h-4 w-4" />
          </div>
        ),
        variant: 'filled' as const,
        styles: {
          content: { background: 'var(--muted)', color: 'var(--foreground)' },
        },
        messageRender: (content: any) => (
          <div className="note-prose note-prose--compact">
            <ReactMarkdown remarkPlugins={[remarkGfm]} components={markdownComponents}>
              {typeof content === 'string' ? content : String(content)}
            </ReactMarkdown>
          </div>
        ),
      },
    }),
    [markdownComponents],
  )

  // antd 组件（气泡 / 输入框）跟随明暗主题；气泡内容再叠加 .note-prose 的语义色
  const antdConfig = useMemo(
    () => ({
      algorithm: dark ? antdTheme.darkAlgorithm : antdTheme.defaultAlgorithm,
      token: { colorPrimary: '#3c77fb', borderRadius: 8 },
    }),
    [dark],
  )

  if (indexStatus === null || indexStatus === 'indexing' || indexStatus === 'idle') {
    return (
      <ConfigProvider theme={antdConfig}>
        <div className="text-muted-foreground flex h-full flex-col items-center justify-center gap-3">
          <Loader2 className="h-6 w-6 animate-spin" />
          <div className="text-center">
            <p className="text-sm font-medium">正在索引笔记内容...</p>
            <p className="mt-1 text-xs">首次使用需下载 Embedding 模型（约 80MB），请耐心等待</p>
          </div>
        </div>
      </ConfigProvider>
    )
  }

  if (indexStatus === 'failed') {
    return (
      <ConfigProvider theme={antdConfig}>
        <div className="text-muted-foreground flex h-full flex-col items-center justify-center gap-2">
          <span className="text-sm">索引失败，请重试</span>
          <Button
            size="sm"
            variant="outline"
            onClick={async () => {
              setIndexStatus('indexing')
              try {
                await indexTask(taskId)
              } catch {
                toast.error('索引请求失败')
                setIndexStatus('failed')
              }
            }}
          >
            重新索引
          </Button>
        </div>
      </ConfigProvider>
    )
  }

  return (
    <ConfigProvider theme={antdConfig}>
      <div className="bg-background flex h-full flex-col border-l border-border">
        {/* 头部 */}
        <div className="border-border flex items-center justify-between border-b px-3 py-2">
          <div className="flex min-w-0 items-center gap-2">
            <span className="text-sm font-medium">AI 问答</span>
            {/* 问答只索引总结与转写，不含第二份产出，避免用户以为能问到清洗稿 */}
            <span
              className="text-muted-foreground hidden truncate text-[11px] sm:inline"
              title="问答基于总结与转写索引，不包含书面原文"
            >
              不包含书面原文
            </span>
          </div>
          <div className="flex items-center gap-1">
            <Button
              variant="ghost"
              size="sm"
              className="text-muted-foreground hover:text-foreground h-7 px-2"
              onClick={() => onModeChange(mode === 'half' ? 'full' : 'half')}
              title={mode === 'half' ? '全屏' : '半屏'}
            >
              {mode === 'half' ? (
                <Maximize2 className="h-3.5 w-3.5" />
              ) : (
                <Minimize2 className="h-3.5 w-3.5" />
              )}
            </Button>
            {messages.length > 0 && (
              <Button
                variant="ghost"
                size="sm"
                className="text-muted-foreground hover:text-destructive h-7 px-2"
                onClick={() => clearChat(taskId)}
              >
                <Trash2 className="h-3.5 w-3.5" />
              </Button>
            )}
          </div>
        </div>

        {/* 消息列表 */}
        <div className="flex-1 overflow-hidden">
          {messages.length === 0 && !loading ? (
            <div className="text-muted-foreground flex h-full items-center justify-center text-center text-sm">
              <div>
                <p>针对笔记内容提问</p>
                <p className="mt-1 text-xs">例如：这个视频的核心观点是什么？</p>
              </div>
            </div>
          ) : (
            <Bubble.List items={bubbleItems} roles={roles} style={{ height: '100%' }} />
          )}
        </div>

        {/* 输入区域 */}
        <div className="border-border border-t px-3 py-2">
          <Sender
            value={input}
            onChange={setInput}
            onSubmit={handleSend}
            loading={loading}
            placeholder="输入你的问题..."
          />
        </div>
      </div>
    </ConfigProvider>
  )
}
