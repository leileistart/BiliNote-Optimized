import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  AlertTriangle,
  ChevronDown,
  ChevronUp,
  Cloud,
  Cpu,
  RefreshCw,
  ShieldAlert,
  Zap,
} from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { getSystemCapabilities, recheckSystemCapabilities, SystemCapabilitiesResponse } from '@/services/system'
import { getTranscriberConfig, TranscriberConfig } from '@/services/transcriber'

/**
 * 首页「本次使用：GPU / CPU / 在线转写 + 为什么」状态条。
 *
 * 为什么放在首页：2.5.0 实机里用户看到「CUDA 启用」的日志，但第一次转写后端直接退出，
 * 完全不知道自己实际用的是哪个设备、为什么。这里把「结论 + 原因」放在最显眼的位置，
 * 展开后能看到缺失的 DLL、检查过的目录，并能直接跳到「设备与性能」重新检测。
 */

const ONLINE_ENGINE_LABEL: Record<string, string> = {
  bcut: '必剪（在线）',
  kuaishou: '快手（在线）',
  groq: 'Groq（在线）',
  'mlx-whisper': 'MLX Whisper（本地 macOS）',
}

type Tone = 'gpu' | 'cpu' | 'online' | 'danger'

interface Summary {
  tone: Tone
  label: string
  shortReason: string
  fullReason: string
  icon: 'gpu' | 'cpu' | 'online' | 'warn'
}

function buildSummary(
  caps: SystemCapabilitiesResponse | null,
  config: TranscriberConfig | null,
): Summary {
  const type = config?.transcriber_type || 'fast-whisper'

  // 在线引擎没有 GPU/CPU 概念：直接说明「在线转写」，避免用户误以为自己开了 GPU
  if (type && type !== 'fast-whisper' && ONLINE_ENGINE_LABEL[type]) {
    return {
      tone: 'online',
      label: `在线转写 · ${ONLINE_ENGINE_LABEL[type]}`,
      shortReason: '音频会上传到在线引擎转写，不使用本机显卡',
      fullReason: '当前转写器是在线引擎，音频会上传到对应服务，因此不受本机显卡与 cuDNN 影响。',
      icon: 'online',
    }
  }

  const device = caps?.device
  const safe = caps?.safe_mode
  const risky = Boolean(device?.forced_cuda_failed)
  const isGpu = device?.device === 'cuda'
  const reason = device?.reason || caps?.capabilities?.reason || '设备状态未知'
  const firstLine = reason.split('\n')[0]

  if (risky) {
    return {
      tone: 'danger',
      label: 'CPU 转写（已强制 cuda 但不可用）',
      shortReason: firstLine,
      fullReason: reason,
      icon: 'warn',
    }
  }

  if (safe?.active && !isGpu) {
    return {
      tone: 'cpu',
      label: `CPU 转写 · 安全模式（${safe.model_size || 'tiny'}）`,
      shortReason: '上次运行未正常退出，已自动降级；确认稳定后可重新启用 GPU',
      fullReason: `${safe.reason || ''}\n${reason}`.trim(),
      icon: 'warn',
    }
  }

  return {
    tone: isGpu ? 'gpu' : 'cpu',
    label: isGpu ? 'GPU 加速' : 'CPU 转写',
    shortReason: firstLine,
    fullReason: reason,
    icon: isGpu ? 'gpu' : 'cpu',
  }
}

const TONE_CLASS: Record<Tone, string> = {
  gpu: 'border-green-500/30 bg-green-500/10 text-green-700 dark:text-green-300',
  cpu: 'border-amber-500/30 bg-amber-500/10 text-amber-700 dark:text-amber-300',
  online: 'border-sky-500/30 bg-sky-500/10 text-sky-700 dark:text-sky-300',
  danger: 'border-red-500/40 bg-red-500/10 text-red-700 dark:text-red-300',
}

const DeviceStatusStrip = () => {
  const [caps, setCaps] = useState<SystemCapabilitiesResponse | null>(null)
  const [config, setConfig] = useState<TranscriberConfig | null>(null)
  const [expanded, setExpanded] = useState(false)
  const [refreshing, setRefreshing] = useState(false)
  const [failed, setFailed] = useState(false)

  const load = useCallback(async () => {
    try {
      const [capabilities, cfg] = await Promise.all([
        getSystemCapabilities(),
        getTranscriberConfig().catch(() => null),
      ])
      setCaps(capabilities)
      setConfig(cfg)
      setFailed(false)
    } catch {
      // 老版本后端 / 后端未就绪：状态条静默隐藏，不影响首页其他功能
      setFailed(true)
    }
  }, [])

  useEffect(() => {
    load()
  }, [load])

  if (failed || (!caps && !config)) return null

  const summary = buildSummary(caps, config)
  const Icon = summary.icon === 'gpu'
    ? Zap
    : summary.icon === 'online'
      ? Cloud
      : summary.icon === 'warn'
        ? ShieldAlert
        : Cpu

  const missing = caps?.capabilities?.missing || []
  const checkedPaths = caps?.capabilities?.checked_paths || []
  const cooldown = caps?.cooldown

  const handleRecheck = async () => {
    setRefreshing(true)
    try {
      const data = await recheckSystemCapabilities()
      setCaps(data)
      await load()
    } finally {
      setRefreshing(false)
    }
  }

  return (
    <div className={`border-b px-3 py-1.5 text-xs ${TONE_CLASS[summary.tone]}`}>
      <div className="flex items-center gap-2">
        <Icon className="h-3.5 w-3.5 shrink-0" />
        <span className="shrink-0 font-medium">本次使用：{summary.label}</span>
        <span className="min-w-0 flex-1 truncate opacity-80" title={summary.fullReason}>
          {summary.shortReason}
        </span>
        <button
          type="button"
          className="flex shrink-0 items-center gap-0.5 rounded px-1 py-0.5 hover:bg-black/5 dark:hover:bg-white/10"
          onClick={() => setExpanded(v => !v)}
        >
          {expanded ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
          为什么
        </button>
      </div>

      {expanded && (
        <div className="mt-1.5 space-y-1.5 border-t border-current/20 pt-1.5">
          <p className="whitespace-pre-wrap break-words leading-relaxed opacity-90">
            {summary.fullReason}
          </p>

          {caps && (
            <div className="flex flex-wrap gap-x-4 gap-y-1 opacity-90">
              <span>
                探测结果：
                <Badge variant={caps.capabilities.ok ? 'default' : 'secondary'} className="ml-1 h-4 px-1 text-[10px]">
                  {caps.capabilities.ok ? '可用 GPU' : (caps.capabilities.reason_code || 'CPU')}
                </Badge>
              </span>
              {caps.capabilities.gpu_name && <span className="truncate">显卡：{caps.capabilities.gpu_name}</span>}
              {caps.capabilities.vram_mb ? <span>显存：{caps.capabilities.vram_mb}MB</span> : null}
              {caps.capabilities.driver_version && <span>驱动：{caps.capabilities.driver_version}</span>}
              {caps.capabilities.cached && caps.capabilities.cache?.age_seconds !== undefined && (
                <span className="opacity-70">（缓存 {caps.capabilities.cache.age_seconds}s）</span>
              )}
            </div>
          )}

          {missing.length > 0 && (
            <div className="flex items-start gap-1">
              <AlertTriangle className="mt-0.5 h-3 w-3 shrink-0" />
              <span className="break-all">缺少运行库：{missing.join('、')}</span>
            </div>
          )}

          {cooldown?.active && (
            <div className="flex items-start gap-1">
              <AlertTriangle className="mt-0.5 h-3 w-3 shrink-0" />
              <span>
                GPU 失败冷却中（到 {cooldown.until}，剩 {cooldown.remaining_days} 天）
              </span>
            </div>
          )}

          {checkedPaths.length > 0 && (
            <details>
              <summary className="cursor-pointer select-none opacity-80">
                已检查的 {checkedPaths.length} 个运行库目录（{checkedPaths.filter(p => p.exists).length} 个存在）
              </summary>
              <ul className="mt-1 space-y-0.5">
                {checkedPaths.slice(0, 20).map(item => (
                  <li key={`${item.source}-${item.path}`} className="break-all font-mono text-[11px] opacity-80">
                    {item.exists ? '✓' : '✗'} {item.path}
                  </li>
                ))}
              </ul>
            </details>
          )}

          <div className="flex flex-wrap items-center gap-2">
            <Button size="sm" variant="outline" className="h-6 gap-1 px-2 text-[11px]" disabled={refreshing} onClick={handleRecheck}>
              {refreshing ? <RefreshCw className="h-3 w-3 animate-spin" /> : <RefreshCw className="h-3 w-3" />}
              重新检测
            </Button>
            <Link to="/settings/transcriber" className="underline underline-offset-2 hover:opacity-80">
              打开「设备与性能」
            </Link>
          </div>
        </div>
      )}
    </div>
  )
}

export default DeviceStatusStrip
