/**
 * GPU 能力与分层引导（「安装即用」口径）。
 *
 * Windows 安装包已默认随包内置 CUDA 运行库（cuDNN / cuBLAS / CUDA Runtime），
 * 因此正常用户首屏只看到一句话结论：GPU 已就绪，或无 NVIDIA 显卡时 CPU 照常用。
 * 信息分三层，避免把补库教程、18 条路径和错误码压给零基础用户：
 *   1) 核心层（直接可见）：状态徽章、一句话结论与影响
 *   2) 引导层（默认折叠）：仅源码部署 / 自定义精简包缺库时才需要，含前置条件与编号步骤
 *   3) 详情层（默认折叠）：重新检测 / 打开安装目录、硬件明细、错误码、检查目录清单
 *
 * 文案由后端 /system_capabilities 的 guidance 字段根据本机实际探测结果动态生成，
 * 这里只负责渲染，不写死显卡型号、盘符、固定版本或安装路径。
 */
import { useState } from 'react'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  FolderOpen,
  Info,
  Loader2,
  RefreshCw,
  XCircle,
} from 'lucide-react'
import type {
  CapabilityPath,
  GpuGuidance as GpuGuidanceData,
  SafeModeStatus,
  GpuCooldown,
  SystemCapabilities,
} from '@/services/system'

export interface GpuGuidanceProps {
  capabilities?: SystemCapabilities | null
  device?: 'cuda' | 'cpu' | null
  deviceMode?: string
  deviceReason?: string
  reasonCode?: string
  safeMode?: SafeModeStatus | null
  cooldown?: GpuCooldown | null
  checkedPaths?: CapabilityPath[]
  onRecheck?: () => void
  rechecking?: boolean
  onOpenInstallDir?: () => void
  canOpenInstallDir?: boolean
  /** 部署监控页本身是详情页，可默认展开目录清单；设置页默认折叠 */
  defaultExpandPaths?: boolean
  /** 卡片外层由调用方提供时（如设置页「设备与性能」）用 true 去掉重复 Card */
  embedded?: boolean
}

function GpuGuidanceBlock({
  capabilities,
  device,
  deviceMode,
  deviceReason,
  reasonCode,
  safeMode,
  cooldown,
  checkedPaths,
  onRecheck,
  rechecking,
  onOpenInstallDir,
  canOpenInstallDir,
  defaultExpandPaths = false,
  embedded = false,
}: GpuGuidanceProps) {
  const [showPitfalls, setShowPitfalls] = useState(false)
  const [showDetails, setShowDetails] = useState(defaultExpandPaths)

  const guidance: GpuGuidanceData | undefined = capabilities?.guidance
  const isCuda = (device ?? capabilities?.device) === 'cuda'
  const headline = guidance?.headline || (isCuda ? 'GPU 加速已就绪' : '当前使用 CPU 转写，软件可以正常使用')
  const impact = guidance?.impact || (isCuda ? '转写将使用 GPU 加速' : '能正常生成笔记，只是转写速度慢一些')
  const code = reasonCode || guidance?.diagnostics?.reason_code || capabilities?.reason_code || ''
  const dirs = checkedPaths?.length
    ? checkedPaths
    : (capabilities?.checked_paths ?? [])
  const existingCount = dirs.filter((d) => d.exists).length

  const body = (
    <div className="space-y-3 text-sm">
      {/* 核心层：一句话结论 + 影响，明确「不用修也能用」 */}
      <div className="flex flex-wrap items-start gap-2">
        <Badge variant={isCuda ? 'default' : 'secondary'} className={isCuda ? 'bg-green-500 hover:bg-green-600' : ''}>
          {isCuda ? 'GPU 加速' : 'CPU 转写'}
        </Badge>
        <span className="font-medium">{headline}</span>
      </div>
      <p className="text-muted-foreground text-xs leading-relaxed">{impact}</p>

      {safeMode?.active && (
        <div className="rounded-md border border-red-500/40 bg-red-500/10 p-2 text-xs leading-relaxed text-red-700 dark:text-red-300">
          <div className="flex items-center gap-1 font-medium">
            <AlertTriangle className="h-3.5 w-3.5" />
            安全模式已开启（CPU + {safeMode.model_size || 'tiny'}）
          </div>
          <p className="mt-1">{safeMode.reason}</p>
        </div>
      )}
      {cooldown?.active && (
        <p className="text-xs text-amber-600 dark:text-amber-300">
          GPU 失败冷却中：到 {cooldown.until}（剩 {cooldown.remaining_days} 天）
        </p>
      )}

      {/* 引导层：默认折叠。安装包已随包内置运行库，只有源码部署 / 自定义精简包才需要展开 */}
      {guidance && guidance.steps.length > 0 && (
        <details className="rounded-md border border-amber-500/40 bg-amber-500/10 p-3 text-xs leading-relaxed text-amber-900 dark:text-amber-200">
          <summary className="flex cursor-pointer select-none items-center gap-1 font-medium">
            <Info className="h-3.5 w-3.5 shrink-0" />
            手动补库步骤（仅源码部署 / 自定义精简包需要，安装版可忽略）
          </summary>
          <div className="mt-2 space-y-2">
            {guidance.prerequisites.length > 0 && (
              <div>
                <div className="font-medium">开始之前</div>
                <ul className="mt-1 list-disc space-y-0.5 pl-5">
                  {guidance.prerequisites.map((item, index) => (
                    <li key={index}>{item}</li>
                  ))}
                </ul>
              </div>
            )}

            <ol className="space-y-2">
              {guidance.steps.map((step, index) => (
                <li key={index} className="rounded border border-amber-500/25 bg-background/60 p-2">
                  <div className="font-medium">第 {index + 1} 步｜{step.title}</div>
                  <p className="mt-1">动作：{step.action}</p>
                  <p className="mt-0.5 opacity-80">预期结果：{step.expected}</p>
                </li>
              ))}
            </ol>

            {guidance.pitfalls.length > 0 && (
              <div>
                <button
                  type="button"
                  className="flex items-center gap-1 font-medium underline-offset-2 hover:underline"
                  onClick={() => setShowPitfalls((v) => !v)}
                >
                  <ChevronDown className={`h-3.5 w-3.5 transition-transform ${showPitfalls ? 'rotate-180' : ''}`} />
                  卡住了？看常见处理方式（{guidance.pitfalls.length}）
                </button>
                {showPitfalls && (
                  <ul className="mt-1 space-y-1.5 pl-3">
                    {guidance.pitfalls.map((item, index) => (
                      <li key={index} className="rounded bg-background/60 p-2">
                        <div className="font-medium">现象：{item.symptom}</div>
                        <div className="opacity-80">原因：{item.cause}</div>
                        <div>怎么办：{item.fix}</div>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            )}
            <p className="opacity-80">完成判据：{guidance.success_criteria}</p>
          </div>
        </details>
      )}

      {/* 详情层：诊断与操作入口默认折叠，不打扰新手；排错时一条不缺 */}
      <details
        className="rounded-md border border-border px-3 py-2 text-xs"
        open={showDetails}
        onToggle={(event) => setShowDetails((event.target as HTMLDetailsElement).open)}
      >
        <summary className="text-muted-foreground cursor-pointer select-none">
          技术详情（硬件 / 错误码 / 已检查目录 {existingCount}/{dirs.length}）
        </summary>
        <div className="mt-2 space-y-2">
          <div className="flex flex-wrap items-center gap-2">
            {onRecheck && (
              <Button
                size="sm"
                variant="outline"
                className="h-7 gap-1 px-2 text-xs"
                disabled={rechecking}
                onClick={onRecheck}
              >
                {rechecking ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RefreshCw className="h-3.5 w-3.5" />}
                重新检测 GPU 运行库
              </Button>
            )}
            {canOpenInstallDir && onOpenInstallDir && (
              <Button
                size="sm"
                variant="outline"
                className="h-7 gap-1 px-2 text-xs"
                onClick={onOpenInstallDir}
              >
                <FolderOpen className="h-3.5 w-3.5" />
                打开安装目录
              </Button>
            )}
          </div>
          <div className="grid gap-1 text-xs sm:grid-cols-2">
            {capabilities?.gpu_name && (
              <div className="flex justify-between gap-2">
                <span className="text-muted-foreground">显卡</span>
                <span className="truncate text-right">{capabilities.gpu_name}</span>
              </div>
            )}
            {capabilities?.vram_mb != null && (
              <div className="flex justify-between gap-2">
                <span className="text-muted-foreground">显存</span>
                <span className="font-mono">{capabilities.vram_mb} MB</span>
              </div>
            )}
            {capabilities?.driver_version && (
              <div className="flex justify-between gap-2">
                <span className="text-muted-foreground">显卡驱动</span>
                <span className="font-mono">{capabilities.driver_version}</span>
              </div>
            )}
            {deviceMode && (
              <div className="flex justify-between gap-2">
                <span className="text-muted-foreground">设备策略</span>
                <span className="font-mono">{deviceMode}（WHISPER_DEVICE）</span>
              </div>
            )}
            {code && (
              <div className="flex justify-between gap-2">
                <span className="text-muted-foreground">错误码</span>
                <span className="break-all text-right font-mono">{code}</span>
              </div>
            )}
            {capabilities?.probed_at && (
              <div className="flex justify-between gap-2">
                <span className="text-muted-foreground">探测时间</span>
                <span className="font-mono">
                  {capabilities.probed_at}{capabilities.cached ? '（缓存）' : ''}
                </span>
              </div>
            )}
          </div>
          {deviceReason && <p className="text-muted-foreground leading-relaxed">{deviceReason}</p>}
          {capabilities?.reason_code && deviceReason && !deviceReason.includes(capabilities.reason_code) && (
            <p className="text-muted-foreground font-mono">{capabilities.reason_code}</p>
          )}
          {dirs.length > 0 && (
            <div>
              <div className="text-muted-foreground mb-1">
                已检查的运行库目录（存在 {existingCount} / 共 {dirs.length}）
              </div>
              <ul className="space-y-0.5">
                {dirs.slice(0, 30).map((dir) => (
                  <li key={`${dir.source}-${dir.path}`} className="flex items-start gap-1 break-all">
                    {dir.exists ? (
                      <CheckCircle2 className="mt-0.5 h-3 w-3 shrink-0 text-green-500" />
                    ) : (
                      <XCircle className="mt-0.5 h-3 w-3 shrink-0 text-neutral-400" />
                    )}
                    <span className="font-mono">{dir.path}</span>
                    <span className="shrink-0 text-neutral-400">[{dir.source}]</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      </details>
    </div>
  )

  if (embedded) return body

  return (
    <Card>
      <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
        <CardTitle className="text-lg font-medium">CUDA GPU</CardTitle>
      </CardHeader>
      <CardContent>{body}</CardContent>
    </Card>
  )
}

export function GpuGuidanceCard(props: GpuGuidanceProps) {
  return <GpuGuidanceBlock {...props} />
}

export function GpuGuidanceEmbedded(props: GpuGuidanceProps) {
  return <GpuGuidanceBlock {...props} embedded />
}
