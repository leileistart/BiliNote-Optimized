import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { ScrollArea } from '@/components/ui/scroll-area'
import {
    Server,
    AudioLines,
    Film,
    RefreshCw,
    CheckCircle2,
    XCircle,
    Loader2,
    FolderOpen,
    ExternalLink
} from 'lucide-react'
import { useState, useEffect, useCallback } from 'react'
import { getDeployStatus, DeployStatus } from '@/services/system'
import { GpuGuidanceEmbedded } from '@/components/gpu/GpuGuidanceCard'
import { getGpuRuntime } from '@/services/transcriber'
import {
    isDesktop,
    openExternalUrl,
    openInstallDirectory,
    restartBackendSidecar,
} from '@/services/desktop'

const FFMPEG_DOWNLOAD_PAGE = 'https://www.gyan.dev/ffmpeg/builds/'
const FFMPEG_SOURCE_LABEL: Record<string, string> = {
    env: '安装目录/环境变量 FFMPEG_BIN_PATH',
    bundled: '安装包随包',
    path: '系统 PATH',
}

export default function Monitor() {
    const [status, setStatus] = useState<DeployStatus | null>(null)
    const [loading, setLoading] = useState(true)
    const [error, setError] = useState<string | null>(null)
    const [lastUpdated, setLastUpdated] = useState<Date | null>(null)
    const [rechecking, setRechecking] = useState(false)
    const [recheckNotice, setRecheckNotice] = useState('')

    const fetchStatus = useCallback(async () => {
        try {
            setLoading(true)
            setError(null)
            const data = await getDeployStatus()
            setStatus(data)
            setLastUpdated(new Date())
        } catch (err) {
            setError('无法连接到后端服务')
            setStatus(null)
        } finally {
            setLoading(false)
        }
    }, [])

    // 重新检测：桌面端把 ffmpeg.exe 放进安装目录后，后端只在启动时读 FFMPEG_BIN_PATH，
    // 所以要先重启 sidecar 再拉状态，否则会一直显示「未安装」。
    const recheckFfmpeg = useCallback(async () => {
        setRechecking(true)
        setRecheckNotice('')
        try {
            if (isDesktop) {
                await restartBackendSidecar()
                await new Promise(resolve => setTimeout(resolve, 2500))
            }
            await fetchStatus()
            setRecheckNotice('已重新检测')
        } catch (e: unknown) {
            const msg = typeof e === 'string'
                ? e
                : (e as { message?: string } | null)?.message || '未知错误'
            setRecheckNotice(`重新检测失败：${msg}`)
        } finally {
            setRechecking(false)
            setTimeout(() => setRecheckNotice(''), 4000)
        }
    }, [fetchStatus])

    useEffect(() => {
        fetchStatus()
        // 自动刷新（每 30 秒）
        const interval = setInterval(fetchStatus, 30000)
        return () => clearInterval(interval)
    }, [fetchStatus])

    // GPU 运行库重新检测：只清后端 10 秒预检缓存，不需要重启 sidecar。
    // 用户按提示把 cudnn_*.dll / cublas*.dll 放好后点一下就能确认是否生效。
    const [recheckingGpu, setRecheckingGpu] = useState(false)
    const [gpuNotice, setGpuNotice] = useState('')

    const recheckGpu = useCallback(async () => {
        setRecheckingGpu(true)
        setGpuNotice('')
        try {
            const data = await getGpuRuntime(true)
            await fetchStatus()
            setGpuNotice(
                data.device.device === 'cuda'
                    ? 'CUDA 运行库齐全，已完成 GPU 预检'
                    : `仍将使用 CPU：${data.device.reason.split('\n')[0]}`,
            )
        } catch (e: unknown) {
            const msg = typeof e === 'string'
                ? e
                : (e as { message?: string } | null)?.message || '未知错误'
            setGpuNotice(`重新检测失败：${msg}`)
        } finally {
            setRecheckingGpu(false)
            setTimeout(() => setGpuNotice(''), 6000)
        }
    }, [fetchStatus])

    const StatusBadge = ({ ok, label }: { ok: boolean; label?: string }) => (
        <Badge
            variant={ok ? 'default' : 'destructive'}
            className={ok ? 'bg-green-500 hover:bg-green-600' : ''}
        >
            {ok ? (
                <><CheckCircle2 className="mr-1 h-3 w-3" />{label || '正常'}</>
            ) : (
                <><XCircle className="mr-1 h-3 w-3" />{label || '异常'}</>
            )}
        </Badge>
    )

    // 实际转写设备 / 预检缺失项：GPU「被探测到」不等于「能安全推理」，
    // 缺 cuDNN 时 ctranslate2 会原生崩溃（整个后端退出），监控页必须显示真正用的设备。
    const whisperDevice = status?.whisper.device || status?.cuda.device || null
    const deviceMode = status?.whisper.device_mode || status?.cuda.device_mode || 'auto'
    const deviceReason = status?.whisper.device_reason || status?.cuda.device_reason || ''
    // 与「设置 → 设备与性能」同源：错误码 + 安全模式 + 冷却，避免两个页面对同一件事说法不一致
    const reasonCode = status?.whisper.device_reason_code || status?.cuda.device_reason_code || ''
    const safeMode = status?.safe_mode
    const cooldown = status?.cooldown

    return (
        <ScrollArea className="h-full overflow-y-auto bg-background">
            <div className="container wide">
                {/* Header */}
                <div className="mb-8 flex items-center justify-between">
                    <div>
                        <h1>部署监控</h1>
                        <p className="text-muted-foreground text-sm">
                            实时监控系统各组件运行状态
                        </p>
                    </div>
                    <div className="flex items-center gap-4">
                        {lastUpdated && (
                            <span className="text-muted-foreground text-xs">
                                最后更新: {lastUpdated.toLocaleTimeString()}
                            </span>
                        )}
                        <Button
                            variant="outline"
                            size="sm"
                            onClick={fetchStatus}
                            disabled={loading}
                        >
                            {loading ? (
                                <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                            ) : (
                                <RefreshCw className="mr-2 h-4 w-4" />
                            )}
                            刷新
                        </Button>
                    </div>
                </div>

                {error && (
                    <div className="mb-6 rounded-lg border border-red-200 bg-red-50 p-4 text-red-700">
                        {error}
                    </div>
                )}

                {/* Status Cards */}
                <div className="grid grid-cols-1 gap-6 md:grid-cols-2">
                    {/* Backend FastAPI */}
                    <Card>
                        <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
                            <CardTitle className="text-lg font-medium">
                                <Server className="mr-2 inline h-5 w-5 text-blue-500" />
                                后端 FastAPI
                            </CardTitle>
                            {status && <StatusBadge ok={status.backend.status === 'running'} label="运行中" />}
                        </CardHeader>
                        <CardContent>
                            {loading && !status ? (
                                <div className="flex items-center gap-2 text-gray-500">
                                    <Loader2 className="h-4 w-4 animate-spin" />
                                    加载中...
                                </div>
                            ) : status ? (
                                <div className="space-y-2 text-sm">
                                    <div className="flex justify-between">
                                        <span className="text-muted-foreground">状态:</span>
                                        <span className={status.backend.status === 'running' ? 'font-medium text-green-600' : 'font-medium text-red-600'}>
                                            {status.backend.status === 'running' ? '运行中' : status.backend.status}
                                        </span>
                                    </div>
                                    <div className="flex justify-between">
                                        <span className="text-muted-foreground">端口:</span>
                                        <span className="font-mono">{status.backend.port}</span>
                                    </div>
                                </div>
                            ) : null}
                        </CardContent>
                    </Card>

                    {/* CUDA GPU：核心结论 + 动态分层引导，技术目录与错误码默认折叠 */}
                    <Card>
                        <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
                            <CardTitle className="text-lg font-medium">CUDA GPU</CardTitle>
                        </CardHeader>
                        <CardContent>
                            {loading && !status ? (
                                <div className="flex items-center gap-2 text-muted-foreground">
                                    <Loader2 className="h-4 w-4 animate-spin" />
                                    加载中...
                                </div>
                            ) : status ? (
                                <div className="space-y-2">
                                    <GpuGuidanceEmbedded
                                        capabilities={status.capabilities}
                                        device={whisperDevice}
                                        deviceMode={deviceMode}
                                        deviceReason={deviceReason}
                                        reasonCode={reasonCode}
                                        safeMode={safeMode}
                                        cooldown={cooldown}
                                        checkedPaths={status.cuda.checked_paths}
                                        onRecheck={recheckGpu}
                                        rechecking={recheckingGpu}
                                        onOpenInstallDir={() => openInstallDirectory().catch(() => setGpuNotice('打开安装目录失败'))}
                                        canOpenInstallDir={isDesktop}
                                    />
                                    {gpuNotice && (
                                        <p className="text-muted-foreground text-xs">{gpuNotice}</p>
                                    )}
                                </div>
                            ) : null}
                        </CardContent>
                    </Card>

                    {/* Whisper Model */}
                    <Card>
                        <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
                            <CardTitle className="text-lg font-medium">
                                <AudioLines className="mr-2 inline h-5 w-5 text-purple-500" />
                                Whisper 模型
                            </CardTitle>
                            {status && (() => {
                                const isLocal = status.whisper.transcriber_type === 'fast-whisper' || status.whisper.transcriber_type === 'mlx-whisper'
                                if (!isLocal) return <StatusBadge ok={true} label="在线引擎" />
                                return <StatusBadge ok={status.whisper.downloaded} label={status.whisper.downloaded ? '已下载' : '未下载'} />
                            })()}
                        </CardHeader>
                        <CardContent>
                            {loading && !status ? (
                                <div className="flex items-center gap-2 text-gray-500">
                                    <Loader2 className="h-4 w-4 animate-spin" />
                                    加载中...
                                </div>
                            ) : status ? (
                                <div className="space-y-2 text-sm">
                                    <div className="flex justify-between">
                                        <span className="text-muted-foreground">模型大小:</span>
                                        <span className="font-medium">{status.whisper.model_size}</span>
                                    </div>
                                    <div className="flex justify-between">
                                        <span className="text-muted-foreground">转写引擎:</span>
                                        <span className="font-mono">{status.whisper.transcriber_type}</span>
                                    </div>
                                    {(status.whisper.transcriber_type === 'fast-whisper' || status.whisper.transcriber_type === 'mlx-whisper') && (
                                        <div className="flex justify-between">
                                            <span className="text-muted-foreground">本地下载:</span>
                                            <span className={status.whisper.downloaded ? 'font-medium text-green-600' : 'font-medium text-amber-600'}>
                                                {status.whisper.downloaded ? '已就绪' : '未下载（首次转写会触发下载）'}
                                            </span>
                                        </div>
                                    )}
                                    {/* 本地模型目录透明化：到底在哪些目录找、找到了什么 */}
                                    {status.whisper.model_dir && (
                                        <div className="flex justify-between gap-4">
                                            <span className="shrink-0 text-muted-foreground">模型目录:</span>
                                            <span className="break-all text-right font-mono text-xs">{status.whisper.model_dir}</span>
                                        </div>
                                    )}
                                    {status.whisper.resolved_path && (
                                        <div className="flex justify-between gap-4">
                                            <span className="shrink-0 text-muted-foreground">本地命中:</span>
                                            <span className="break-all text-right font-mono text-xs text-green-600">{status.whisper.resolved_path}</span>
                                        </div>
                                    )}
                                    {((status.whisper.search_dirs?.length ?? 0) > 0 || (status.whisper.local_models?.length ?? 0) > 0) && (
                                        <details className="text-xs text-muted-foreground">
                                            <summary className="cursor-pointer select-none">
                                                模型检查路径与本地模型明细
                                            </summary>
                                            <div className="mt-2 space-y-2">
                                                {status.whisper.search_dirs && status.whisper.search_dirs.length > 0 && (
                                                    <div>
                                                        <div className="text-muted-foreground">检查路径:</div>
                                                        <ul className="mt-1 space-y-1">
                                                            {status.whisper.search_dirs.map(dir => (
                                                                <li key={dir.path} className="flex items-start gap-1 break-all">
                                                                    {dir.exists ? (
                                                                        <CheckCircle2 className="mt-0.5 h-3 w-3 shrink-0 text-green-500" />
                                                                    ) : (
                                                                        <XCircle className="mt-0.5 h-3 w-3 shrink-0 text-neutral-400" />
                                                                    )}
                                                                    <span className="font-mono">
                                                                        {dir.path}
                                                                        {!dir.exists && '（不存在）'}
                                                                    </span>
                                                                </li>
                                                            ))}
                                                        </ul>
                                                    </div>
                                                )}
                                                {status.whisper.local_models && status.whisper.local_models.length > 0 && (
                                                    <div>
                                                        <div className="text-muted-foreground">检测到的本地模型:</div>
                                                        <ul className="mt-1 space-y-1">
                                                            {status.whisper.local_models.map(model => (
                                                                <li
                                                                    key={`${model.name}-${model.path}`}
                                                                    className="flex flex-wrap items-center gap-1 break-all"
                                                                >
                                                                    <span className="font-medium">{model.name}</span>
                                                                    <span className={model.complete ? 'text-green-600' : 'text-amber-600'}>
                                                                        {model.complete ? '已就绪' : '缺 model.bin'}
                                                                    </span>
                                                                    <span className="font-mono text-neutral-400">{model.path}</span>
                                                                </li>
                                                            ))}
                                                        </ul>
                                                    </div>
                                                )}
                                            </div>
                                        </details>
                                    )}
                                </div>
                            ) : null}
                        </CardContent>
                    </Card>

                    {/* FFmpeg */}
                    <Card>
                        <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
                            <CardTitle className="text-lg font-medium">
                                <Film className="mr-2 inline h-5 w-5 text-orange-500" />
                                FFmpeg
                            </CardTitle>
                            {status && <StatusBadge ok={status.ffmpeg.available} label={status.ffmpeg.available ? '可用' : '不可用'} />}
                        </CardHeader>
                        <CardContent>
                            {loading && !status ? (
                                <div className="flex items-center gap-2 text-gray-500">
                                    <Loader2 className="h-4 w-4 animate-spin" />
                                    加载中...
                                </div>
                            ) : status ? (
                                <div className="space-y-2 text-sm">
                                    <div className="flex justify-between">
                                        <span className="text-muted-foreground">状态:</span>
                                        <span className={status.ffmpeg.available ? 'font-medium text-green-600' : 'font-medium text-red-600'}>
                                            {status.ffmpeg.available ? '已安装' : '未安装'}
                                        </span>
                                    </div>
                                    {status.ffmpeg.path && (
                                        <div className="flex justify-between gap-4">
                                            <span className="shrink-0 text-muted-foreground">路径:</span>
                                            <span className="break-all text-right font-mono text-xs">{status.ffmpeg.path}</span>
                                        </div>
                                    )}
                                    {status.ffmpeg.available && status.ffmpeg.source && (
                                        <div className="flex justify-between gap-4">
                                            <span className="shrink-0 text-muted-foreground">来源:</span>
                                            <span className="text-xs">
                                                {FFMPEG_SOURCE_LABEL[status.ffmpeg.source] || status.ffmpeg.source}
                                            </span>
                                        </div>
                                    )}
                                    {!status.ffmpeg.available && (
                                        <div className="space-y-2">
                                            <p className="text-xs leading-relaxed text-red-500">
                                                下载视频、抽取音频、截取画面都依赖 FFmpeg。把 <code>ffmpeg.exe</code> 放到
                                                「安装目录\ffmpeg\」，或装到系统 PATH 后点「重新检测」。
                                            </p>
                                            {status.ffmpeg.checked_paths && status.ffmpeg.checked_paths.length > 0 && (
                                                <details className="text-xs text-muted-foreground">
                                                    <summary className="cursor-pointer select-none">已检查的路径（{status.ffmpeg.checked_paths.length}）</summary>
                                                    <ul className="mt-1 space-y-0.5">
                                                        {status.ffmpeg.checked_paths.map(p => (
                                                            <li key={p} className="break-all font-mono">{p}</li>
                                                        ))}
                                                    </ul>
                                                </details>
                                            )}
                                            <div className="flex flex-wrap gap-2">
                                                {isDesktop && (
                                                    <Button
                                                        size="sm"
                                                        variant="outline"
                                                        className="h-7 gap-1 px-2 text-xs"
                                                        onClick={() => openInstallDirectory().catch(() => setRecheckNotice('打开安装目录失败'))}
                                                    >
                                                        <FolderOpen className="h-3.5 w-3.5" />
                                                        打开安装目录
                                                    </Button>
                                                )}
                                                <Button
                                                    size="sm"
                                                    variant="outline"
                                                    className="h-7 gap-1 px-2 text-xs"
                                                    disabled={rechecking}
                                                    onClick={recheckFfmpeg}
                                                >
                                                    {rechecking ? (
                                                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                                                    ) : (
                                                        <RefreshCw className="h-3.5 w-3.5" />
                                                    )}
                                                    重新检测
                                                </Button>
                                                <Button
                                                    size="sm"
                                                    variant="outline"
                                                    className="h-7 gap-1 px-2 text-xs"
                                                    onClick={() => openExternalUrl(FFMPEG_DOWNLOAD_PAGE).catch(() => setRecheckNotice('打开下载页失败'))}
                                                >
                                                    <ExternalLink className="h-3.5 w-3.5" />
                                                    下载页
                                                </Button>
                                            </div>
                                        </div>
                                    )}
                                    {recheckNotice && (
                                        <p className="text-xs text-muted-foreground">{recheckNotice}</p>
                                    )}
                                </div>
                            ) : null}
                        </CardContent>
                    </Card>
                </div>

                {/* Footer Info */}
                <div className="mt-8 text-center text-xs text-gray-400">
                    状态每 30 秒自动刷新
                </div>
            </div>
        </ScrollArea>
    )
}
