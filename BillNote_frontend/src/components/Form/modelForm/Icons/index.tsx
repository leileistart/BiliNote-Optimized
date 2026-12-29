// AI 供应商图标：按需白名单导入。
// 之前用 `import * as Icons from '@lobehub/icons'`（全量 42MB 包），
// 会把几百个图标全部打进 Model 设置页 chunk（3.46MB）；白名单后只有几十 KB。
// 新增供应商图标时在这里加一行即可；未匹配到的名称走下方 custom 占位。
import {
  Anthropic,
  Baichuan,
  ChatGLM,
  Claude,
  Cohere,
  DeepSeek,
  Doubao,
  Fireworks,
  Gemini,
  Grok,
  Groq,
  Hunyuan,
  InternLM,
  Kimi,
  Meta,
  Microsoft,
  Minimax,
  Mistral,
  Moonshot,
  Ollama,
  OpenAI,
  Perplexity,
  Qwen,
  SiliconCloud,
  Spark,
  Stepfun,
  Together,
  Wenxin,
  XAI,
  Yi,
  Zhipu,
} from '@lobehub/icons'
import CustomLogo from '@/assets/customAI.png'

interface AILogoProps {
  name: string // 图标名称（区分大小写！如 OpenAI、DeepSeek）
  style?: 'Color' | 'Text' | 'Outlined' | 'Glyph'
  size?: number
}

const ICONS: Record<string, any> = {
  Anthropic,
  Baichuan,
  ChatGLM,
  Claude,
  Cohere,
  DeepSeek,
  Doubao,
  Fireworks,
  Gemini,
  Grok,
  Groq,
  Hunyuan,
  InternLM,
  Kimi,
  Meta,
  Microsoft,
  Minimax,
  Mistral,
  Moonshot,
  Ollama,
  OpenAI,
  Perplexity,
  Qwen,
  SiliconCloud,
  Spark,
  Stepfun,
  Together,
  Wenxin,
  XAI,
  Yi,
  Zhipu,
}

const lookupIcon = (name: string) => {
  if (!name) return undefined
  return ICONS[name] ?? ICONS[name.toLowerCase()] ?? undefined
}

const AILogo = ({ name, style = 'Color', size = 24 }: AILogoProps) => {
  const Icon = lookupIcon(name)
  if (!Icon) {
    if (name && name !== 'custom') {
      console.warn(`AILogo: 未匹配到图标，使用自定义占位: ${name}`)
    }
    return (
      <span style={{ fontSize: size }}>
        <img src={CustomLogo} alt="CustomLogo" style={{ width: size, height: size }} />
      </span>
    )
  }

  const Variant = Icon[style as keyof typeof Icon]
  if (!Variant) {
    return <Icon size={size} />
  }

  return <Variant size={size} />
}

export default AILogo
