import { useEffect, useMemo, useState } from 'react'
import { Cpu, Languages, Mic, Sparkles } from 'lucide-react'
import { Label } from '@/components/ui/label'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { getTranscriberConfig, type TranscriberConfig } from '@/services/transcriber'
import { cn } from '@/lib/utils'

/**
 * 单任务转写策略（生成页 + 工作台共用）。
 *
 * 背景：以前只有「设置 → 音频转写配置」这一处全局配置，工作台提交时把参数写死，
 * 用户在页面上看不到也改不了转写引擎 / 模型档位 / 设备 / 语言。
 * 这里收敛成同一套选项与默认值，两个入口渲染同一个组件，避免两边漂移。
 */

export type WhisperDevice = 'auto' | 'cpu' | 'cuda'

export interface TranscribeOptionsValue {
  /** 空字符串 = 跟随全局「音频转写配置」 */
  transcriber_type: string
  /** 空字符串 = 跟随全局模型档位 */
  whisper_model_size: string
  whisper_device: WhisperDevice
  /** auto = 自动识别语言 */
  language: string
}

export const DEFAULT_TRANSCRIBE_OPTIONS: TranscribeOptionsValue = {
  transcriber_type: '',
  whisper_model_size: '',
  whisper_device: 'auto',
  language: 'auto',
}

const GLOBAL_VALUE = '__global__'

const FALLBACK_ENGINES = [
  { value: 'fast-whisper', label: 'Faster Whisper（本地）' },
  { value: 'mlx-whisper', label: 'MLX Whisper（本地 macOS）' },
  { value: 'bcut', label: '必剪（在线）' },
  { value: 'kuaishou', label: '快手（在线）' },
  { value: 'groq', label: 'Groq（在线）' },
]

const FALLBACK_MODEL_SIZES = ['tiny', 'base', 'small', 'medium', 'large-v3']

const LANGUAGE_OPTIONS = [
  { value: 'auto', label: '自动识别' },
  { value: 'zh', label: '中文' },
  { value: 'en', label: 'English' },
  { value: 'ja', label: '日本語' },
  { value: 'ko', label: '한국어' },
]

const isLocalEngine = (engine: string) =>
  engine === 'fast-whisper' || engine === 'mlx-whisper'

export interface TranscribeOptionsProps {
  value: TranscribeOptionsValue
  onChange: (next: TranscribeOptionsValue) => void
  disabled?: boolean
  className?: string
}

const TranscribeOptions = ({
  value,
  onChange,
  disabled = false,
  className,
}: TranscribeOptionsProps) => {
  const [config, setConfig] = useState<TranscriberConfig | null>(null)
  const [loadFailed, setLoadFailed] = useState(false)

  useEffect(() => {
    let alive = true
    getTranscriberConfig()
      .then(data => {
        if (alive) setConfig(data)
      })
      .catch(() => {
        if (alive) setLoadFailed(true)
      })
    return () => {
      alive = false
    }
  }, [])

  const engines = config?.available_types?.length ? config.available_types : FALLBACK_ENGINES
  const modelSizes = config?.whisper_model_sizes?.length
    ? config.whisper_model_sizes
    : FALLBACK_MODEL_SIZES

  const globalEngine = config?.transcriber_type || 'fast-whisper'
  const globalModelSize = config?.whisper_model_size || 'medium'
  const effectiveEngine = value.transcriber_type || globalEngine
  const local = isLocalEngine(effectiveEngine)

  const engineLabel = useMemo(
    () => engines.find(item => item.value === globalEngine)?.label || globalEngine,
    [engines, globalEngine],
  )

  const update = (patch: Partial<TranscribeOptionsValue>) => onChange({ ...value, ...patch })

  return (
    <div className={cn('space-y-3', className)}>
      <div className="flex items-start gap-2">
        <Mic className="text-muted-foreground mt-0.5 h-3.5 w-3.5 shrink-0" />
        <div className="min-w-0">
          <p className="text-sm font-medium">转写策略</p>
          <p className="text-muted-foreground mt-0.5 text-xs leading-relaxed">
            只影响本次任务；留空则跟随「设置 → 音频转写配置」的全局值。
          </p>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <div className="space-y-1">
          <Label className="text-xs">转写引擎</Label>
          <Select
            disabled={disabled}
            value={value.transcriber_type || GLOBAL_VALUE}
            onValueChange={next =>
              update({
                transcriber_type: next === GLOBAL_VALUE ? '' : next,
                // 切到在线引擎时清空只对 whisper 有意义的档位/设备
                ...(isLocalEngine(next === GLOBAL_VALUE ? globalEngine : next)
                  ? {}
                  : { whisper_model_size: '', whisper_device: 'auto' as WhisperDevice }),
              })
            }
          >
            <SelectTrigger className="w-full" aria-label="选择转写引擎">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value={GLOBAL_VALUE}>跟随全局（{engineLabel}）</SelectItem>
              {engines.map(item => (
                <SelectItem key={item.value} value={item.value}>
                  {item.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>

        {local && (
          <div className="space-y-1">
            <Label className="text-xs">模型档位</Label>
            <Select
              disabled={disabled}
              value={value.whisper_model_size || GLOBAL_VALUE}
              onValueChange={next =>
                update({ whisper_model_size: next === GLOBAL_VALUE ? '' : next })
              }
            >
              <SelectTrigger className="w-full" aria-label="选择转写模型档位">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value={GLOBAL_VALUE}>跟随全局（{globalModelSize}）</SelectItem>
                {modelSizes.map(size => (
                  <SelectItem key={size} value={size}>
                    {size}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        )}

        {local && (
          <div className="space-y-1">
            <Label className="flex items-center gap-1 text-xs">
              <Cpu className="h-3 w-3" />
              转写设备
            </Label>
            <Select
              disabled={disabled}
              value={value.whisper_device}
              onValueChange={next =>
                update({ whisper_device: next as WhisperDevice })
              }
            >
              <SelectTrigger className="w-full" aria-label="选择转写设备">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="auto">自动（探测到 GPU 才用）</SelectItem>
                <SelectItem value="cuda">GPU（CUDA）</SelectItem>
                <SelectItem value="cpu">CPU</SelectItem>
              </SelectContent>
            </Select>
          </div>
        )}

        <div className="space-y-1">
          <Label className="flex items-center gap-1 text-xs">
            <Languages className="h-3 w-3" />
            语言
          </Label>
          <Select
            disabled={disabled}
            value={value.language}
            onValueChange={next => update({ language: next })}
          >
            <SelectTrigger className="w-full" aria-label="选择转写语言">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {LANGUAGE_OPTIONS.map(item => (
                <SelectItem key={item.value} value={item.value}>
                  {item.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
      </div>

      {!local && (
        <p className="text-muted-foreground flex items-start gap-1 text-xs leading-relaxed">
          <Sparkles className="mt-0.5 h-3 w-3 shrink-0" />
          在线引擎由服务商自动识别语言；模型档位 / 设备仅对本地 Whisper 生效。
        </p>
      )}

      {loadFailed && (
        <p className="text-muted-foreground text-xs">
          没读到后端转写配置，已使用内置选项；保存后仍会按所选值提交。
        </p>
      )}
    </div>
  )
}

export default TranscribeOptions
