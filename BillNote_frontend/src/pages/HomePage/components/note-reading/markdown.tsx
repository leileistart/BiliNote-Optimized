import { Copy, ExternalLink, Play } from 'lucide-react'
import { Prism as SyntaxHighlighter } from 'react-syntax-highlighter'
import {
  atomDark,
  oneLight,
} from 'react-syntax-highlighter/dist/esm/styles/prism'
import toast from 'react-hot-toast'
import NoteImage from './NoteImage'
import { resolveNoteImageSrc } from './reading'

interface MarkdownOptions {
  /** 后端静态资源根地址，修正 /static 开头的图片 */
  baseUrl: string
  /** 跟随明暗主题切换代码高亮配色 */
  dark: boolean
  /** 打开灯箱；简报 / 问答等没有灯箱的场景可以不传 */
  onOpenImage?: (src: string) => void
}

const ORIGIN_TEXT_RE = /^原片\s*@\s*(\d{1,2}):(\d{2})/

/** 给图片挂上「前一个原片时间戳」，灯箱和图片脚注据此跳回原视频。 */
export const remarkOriginTimestamp = () => (tree: any) => {
  let current: { seconds: number; label: string; originUrl: string } | null = null

  const walk = (node: any) => {
    if (!node) return

    if (node.type === 'link') {
      const text = (node.children || [])
        .map((child: any) => child?.value || '')
        .join('')
        .trim()
      const match = ORIGIN_TEXT_RE.exec(text)
      if (match) {
        current = {
          seconds: Number(match[1]) * 60 + Number(match[2]),
          label: `${match[1].padStart(2, '0')}:${match[2]}`,
          originUrl: node.url || '',
        }
      }
    }

    if (node.type === 'image') {
      const altMatch = ORIGIN_TEXT_RE.exec(String(node.alt || '')) ||
        /(\d{1,2}):(\d{2})/.exec(String(node.alt || ''))
      const source = current || (altMatch
        ? {
            seconds: Number(altMatch[1]) * 60 + Number(altMatch[2]),
            label: `${altMatch[1].padStart(2, '0')}:${altMatch[2]}`,
            originUrl: '',
          }
        : null)
      if (source) {
        node.data = {
          ...(node.data || {}),
          hProperties: {
            ...(node.data?.hProperties || {}),
            'data-origin-ts': String(source.seconds),
            'data-origin-label': source.label,
            'data-origin-url': source.originUrl,
          },
        }
      }
    }

    if (Array.isArray(node.children)) node.children.forEach(walk)
  }

  walk(tree)
}

export const createMarkdownComponents = ({ baseUrl, dark, onOpenImage }: MarkdownOptions) => {
  const codeStyle = dark ? atomDark : oneLight

  /** 图片单独成段时，段落换成 div，避免 figure 被放进 <p> 造成非法嵌套。 */
  const NoteImg = ({ src, alt, ...props }: any) => (
    <NoteImage
      src={resolveNoteImageSrc(src || '', baseUrl)}
      alt={alt}
      seconds={props['data-origin-ts']}
      label={props['data-origin-label']}
      originUrl={props['data-origin-url']}
      onOpen={onOpenImage}
    />
  )
  NoteImg.displayName = 'NoteImg'

  /** 标题只透传 id / class，丢弃 mdast 的 node、level，避免落到 DOM 上。 */
  const NoteHeading = ({ as: Tag, children, ...props }: any) => {
    const { node: _node, level: _level, ...rest } = props
    void _node
    void _level
    return <Tag {...rest}>{children}</Tag>
  }

  const NoteParagraph = ({ children }: any) => {
    const containsImage = (node: any): boolean => {
      if (!node) return false
      if (Array.isArray(node)) return node.some(containsImage)
      if (node.type === NoteImg) return true
      return containsImage(node.props?.children)
    }
    if (containsImage(children)) return <div className="note-figure-paragraph">{children}</div>
    return <p>{children}</p>
  }

  const markdownComponents: Record<string, any> = {
    h1: (props: any) => <NoteHeading as="h1" {...props} />,
    h2: (props: any) => <NoteHeading as="h2" {...props} />,
    h3: (props: any) => <NoteHeading as="h3" {...props} />,
    h4: (props: any) => <NoteHeading as="h4" {...props} />,
    p: NoteParagraph,
    a: ({ href, children }: any) => {
      const first = typeof children?.[0] === 'string' ? (children[0] as string) : ''
      const originMatch = ORIGIN_TEXT_RE.exec(first)

      if (originMatch) {
        return (
          <a
            href={href}
            target="_blank"
            rel="noopener noreferrer"
            className="note-time-chip"
            title="跳转到原片对应时间"
          >
            <Play className="h-3 w-3" />
            原片 {originMatch[1].padStart(2, '0')}:{originMatch[2]}
          </a>
        )
      }

      // 笔记内部锚点：交给浏览器原生滚动，目录另有平滑跳转
      if (href?.startsWith('#')) {
        return <a href={href}>{children}</a>
      }

      return (
        <a href={href} target="_blank" rel="noopener noreferrer">
          {children}
          {href?.startsWith('http') && (
            <ExternalLink className="ml-0.5 inline-block h-3 w-3 align-[-1px] opacity-60" />
          )}
        </a>
      )
    },
    img: NoteImg,
    strong: ({ children }: any) => <strong>{children}</strong>,
    li: ({ children }: any) => {
      const rawText = String(children)
      const isFakeHeading = /^(\*\*.+\*\*)$/.test(rawText.trim())
      if (isFakeHeading) {
        return <div className="note-li-heading">{children}</div>
      }
      return <li>{children}</li>
    },
    ul: ({ children }: any) => <ul>{children}</ul>,
    ol: ({ children }: any) => <ol>{children}</ol>,
    blockquote: ({ children }: any) => <blockquote>{children}</blockquote>,
    pre: ({ children }: any) => <>{children}</>,
    code: ({ inline, className, children }: any) => {
      const match = /language-(\w+)/.exec(className || '')
      const codeContent = String(children).replace(/\n$/, '')

      if (!inline && match) {
        return (
          <div className="note-code-block">
            <div className="note-code-head">
              <span>{match[1]}</span>
              <button
                type="button"
                onClick={() => {
                  navigator.clipboard.writeText(codeContent)
                  toast.success('代码已复制')
                }}
                className="note-code-copy"
              >
                <Copy className="h-3 w-3" />
                复制
              </button>
            </div>
            <SyntaxHighlighter
              style={codeStyle}
              language={match[1]}
              PreTag="div"
              wrapLongLines={false}
              customStyle={{
                margin: 0,
                padding: '0.9rem 1rem',
                background: 'transparent',
                fontSize: '0.84rem',
                lineHeight: 1.7,
              }}
            >
              {codeContent}
            </SyntaxHighlighter>
          </div>
        )
      }

      return <code>{children}</code>
    },
    table: ({ children }: any) => (
      <div className="note-table-wrap">
        <table>{children}</table>
      </div>
    ),
    th: ({ children }: any) => <th>{children}</th>,
    td: ({ children }: any) => <td>{children}</td>,
    hr: () => <hr />,
  }

  return markdownComponents
}
