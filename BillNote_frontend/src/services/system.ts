import request from '@/utils/request'

export interface SysHealth {
  backend: 'ok' | 'error'
  ffmpeg: 'ok' | 'missing'
  db: 'ok' | 'error'
  whisper_model: {
    /** 当前选中的模型 size，例如 'tiny' / 'base' / 'large-v3' */
    size: string | null
    /** 转写器类型 */
    type: string | null
    /** 是否已完整下载到本地（仅本地引擎有意义） */
    downloaded: boolean
    /** 是否实际检查过 —— 在线引擎跳过检查时为 false */
    checked: boolean
  }
}

/** 详细健康状态：用于设置页 / 启动诊断。后端始终返回 200，按字段判断各项。 */
export const getSysHealth = async (): Promise<SysHealth> => {
  return await request.get('/sys_health')
}

/** 保留旧 systemCheck 函数名（App.tsx 启动时仍调用），返回值同 getSysHealth。 */
export const systemCheck = getSysHealth

/** 后端扫描到的本地 whisper 模型（app/transcriber/whisper_local_models.py） */
export interface LocalModelInfo {
  /** 归一化后的名称，如 whisper-base → base */
  name: string
  /** 真正传给 faster-whisper 的目录 */
  path: string
  root: string
  source: 'local' | 'hf_cache'
  /** 目录里有 model.bin，可直接加载 */
  complete: boolean
  size_mb: number
}

export interface DeployStatus {
  backend: {
    status: string
    port: number
  }
  cuda: {
    available: boolean
    /** 新增：torch 是否安装。轻量部署没装 torch 时为 false，避免误判为 CUDA 故障 */
    torch_installed?: boolean
    version: string | null
    gpu_name: string | null
    /** 本次转写实际使用的设备（GPU 可被探测到 ≠ 能安全推理） */
    device?: 'cuda' | 'cpu' | null
    /** WHISPER_DEVICE=auto|cpu|cuda */
    device_mode?: string | null
    /** 中文原因：为什么用 GPU / 为什么回退 CPU */
    device_reason?: string | null
    /** 设备类错误码（gpu_cudnn_missing 等），与 /system_capabilities 同源 */
    device_reason_code?: string | null
    /** cuDNN 9 / cuBLAS 12 预检是否通过 */
    precheck_ok?: boolean | null
    /** 显存（MB，来自子进程探测的 nvidia-smi） */
    vram_mb?: number | null
    driver_version?: string | null
    /** 缺失的必需 DLL */
    missing?: string[]
    /** 检查过的运行库目录（脱敏） */
    checked_paths?: CapabilityPath[]
  }
  whisper: {
    model_size: string
    transcriber_type: string
    /** 新增：模型是否已完整下载（fast-whisper 看 model.bin / mlx 看 config.json） */
    downloaded: boolean
    /** 新增：生效的模型目录（设置页「本地模型目录」> WHISPER_MODEL_DIR > 安装版默认） */
    model_dir?: string
    /** 新增：实际检查过的全部目录（含安装目录下 backend/models/whisper 等候选） */
    search_dirs?: { path: string; exists: boolean }[]
    /** 新增：扫描到的模型（含缺 model.bin 的不完整目录，便于排查） */
    local_models?: LocalModelInfo[]
    /** 新增：当前档位解析到的本地模型目录（命不中为 null） */
    resolved_path?: string | null
    /** 新增：实际设备与预检明细（整体结构同 /transcriber_config 的 device） */
    device?: 'cuda' | 'cpu' | null
    device_mode?: string | null
    device_reason?: string | null
    /** 设备类错误码（gpu_cudnn_missing 等） */
    device_reason_code?: string | null
    forced_cuda_failed?: boolean
    gpu_precheck?: {
      supported?: boolean
      cuda_available?: boolean
      ok?: boolean
      missing?: string[]
      optional_missing?: string[]
      loaded?: { name: string; path: string | null }[]
      search_dirs?: { path: string; source: string; exists: boolean }[]
      reason?: string
    }
  }
  ffmpeg: {
    available: boolean
    /** 实际探测到的 ffmpeg 可执行文件路径（随包 / 环境变量 / PATH） */
    path?: string | null
    /** 命中来源：env（FFMPEG_BIN_PATH）/ bundled（安装目录随包）/ path（系统 PATH） */
    source?: 'env' | 'bundled' | 'path' | null
    /** 后端按顺序检查过的候选路径，缺失时用于自查 */
    checked_paths?: string[]
  }
  /** 安全模式（上次异常退出后自动 CPU + tiny） */
  safe_mode?: SafeModeStatus | null
  /** GPU 失败冷却（7 天） */
  cooldown?: GpuCooldown | null
  /** GPU 加速包检测结果（本期只做检测与入口） */
  gpu_pack?: GpuPackStatus | null
  /** 完整能力探测（与 /system_capabilities 同源） */
  capabilities?: SystemCapabilities | null
}

export const getDeployStatus = async (): Promise<DeployStatus> => {
  return await request.get('/deploy_status')
}

// ---- 系统能力探测 v1（客户端配置检测 P0，后端 app/utils/system_capabilities.py）----

export interface CapabilityPath {
  path: string
  source: string
  exists: boolean
}

/** 与硬件型号无关的运行时画像（后端 app/utils/gpu_profile.py 生成） */
export interface GpuProfile {
  scenario: string
  headline: string
  impact: string
  platform: string
  gpu_vendor: string
  nvidia_gpu_detected: boolean
  usable_device: 'cuda' | 'cpu'
  runtime_families: Record<string, string[]>
  missing_groups: Record<string, string[]>
  checked_dir_count: number
  existing_dir_count: number
  reason_code: string
  gpu_name: string | null
  driver_version: string | null
  vram_mb: number | null
}

/** 三层引导：核心结论 → 前置条件 + 编号步骤 + 常见卡点 → 技术诊断 */
export interface GpuGuidance {
  scenario: string
  headline: string
  impact: string
  prerequisites: string[]
  steps: { title: string; action: string; expected: string }[]
  pitfalls: { symptom: string; cause: string; fix: string }[]
  success_criteria: string
  diagnostics?: {
    reason_code?: string
    platform?: string
    runtime_families?: Record<string, string[]>
    checked_dir_count?: number
    existing_dir_count?: number
  }
}

/** 子进程探测的原始结论（已脱敏：路径里的用户名替换为 ***） */
export interface SystemCapabilities {
  version: number
  /** 硬件是否可安全用 GPU（DLL 齐全 + 驱动正常 + ctranslate2 看得到 GPU） */
  ok: boolean
  /** 硬件能力对应设备（不是本次实际设备） */
  device: 'cuda' | 'cpu'
  /** 空字符串表示 ok；否则是 gpu_cudnn_missing 这类错误码 */
  reason_code: string
  reason: string
  gpu_name: string | null
  driver_version: string | null
  vram_mb: number | null
  cuda_runtime_version: string | null
  missing: string[]
  optional_missing: string[]
  checked_paths: CapabilityPath[]
  components: Record<string, Record<string, unknown>>
  probe?: {
    mode?: string
    returncode?: number | null
    duration_ms?: number
    timed_out?: boolean
    crashed?: boolean
    stderr_tail?: string
  }
  probed_at: string
  cached: boolean
  cache?: { ttl_seconds: number; age_seconds: number; refresh_hint: string }
  platform?: string
  /** 普适运行时画像 */
  profile?: GpuProfile
  /** 按探测事实动态生成的分层引导 */
  guidance?: GpuGuidance
}

/** 安全模式：上次异常退出后自动 CPU + tiny，用户可在设置页手动关闭 */
export interface SafeModeStatus {
  active: boolean
  reason: string
  activated_at: string | null
  deactivated_at?: string | null
  crash_detected: boolean
  crash_count: number
  model_size: string | null
  device: string | null
  disabled_by_env?: boolean
  state_dir?: string
  session_started_at?: string | null
}

/** GPU 失败后的 7 天冷却 */
export interface GpuCooldown {
  active: boolean
  until: string | null
  remaining_days: number
  reason: string
  recorded_at: string | null
}

/** 按硬件推荐的 Whisper 档位（首次让用户确认） */
export interface DeviceRecommendation {
  model_size: string
  device: 'cuda' | 'cpu'
  reason: string
  confirmed: boolean
  confirmed_model_size?: string | null
  confirmed_at?: string | null
}

/** GPU 加速包：本期只做检测与入口（不构建安装包、不随主包分发） */
export interface GpuPackStatus {
  manifest_found: boolean
  manifest_path?: string | null
  id?: string
  version?: string | null
  status?: string
  installed: boolean
  present: string[]
  missing: string[]
  targets?: Record<string, string>
  download_url: string | null
  size_hint_mb?: number | null
  requires?: Record<string, unknown>
  install_base?: string
  note: string
}

export interface SystemCapabilitiesResponse {
  version: number
  capabilities: SystemCapabilities
  /** 本次实际会用的设备（含安全模式 / 冷却影响） */
  device: WhisperDeviceStatusLike
  safe_mode: SafeModeStatus
  cooldown: GpuCooldown
  recommendation: DeviceRecommendation
  gpu_pack: GpuPackStatus
  cache?: SystemCapabilities['cache']
}

/** 与 services/transcriber.ts 的 WhisperDeviceStatus 同构（避免循环 import 用结构类型） */
export interface WhisperDeviceStatusLike {
  mode: 'auto' | 'cpu' | 'cuda'
  device: 'cuda' | 'cpu'
  reason: string
  reason_code?: string
  forced_cuda_failed: boolean
  precheck: {
    supported?: boolean
    cuda_available?: boolean
    ok?: boolean
    missing?: string[]
    optional_missing?: string[]
    search_dirs?: CapabilityPath[]
    reason?: string
    reason_code?: string
  }
}

/** 系统能力探测结果（带 600 秒缓存） */
export const getSystemCapabilities = async (): Promise<SystemCapabilitiesResponse> => {
  return await request.get('/system_capabilities')
}

/** 强制重新检测（绕过缓存，并清掉回退 CPU 的转录器单例） */
export const recheckSystemCapabilities = async (): Promise<SystemCapabilitiesResponse> => {
  return await request.post('/system_capabilities/recheck')
}

/** 手动开启 / 关闭安全模式（关闭 = 重新启用 GPU，同时清掉 7 天冷却） */
export const setSafeMode = async (enabled: boolean): Promise<SystemCapabilitiesResponse> => {
  return await request.post('/system_capabilities/safe_mode', { enabled })
}

/** 采用硬件推荐档位（写回转写配置并记录「已确认」） */
export const applyRecommendation = async (
  model_size?: string,
): Promise<{ config: Record<string, unknown>; recommendation: DeviceRecommendation }> => {
  return await request.post('/system_capabilities/apply_recommendation', { model_size })
}

