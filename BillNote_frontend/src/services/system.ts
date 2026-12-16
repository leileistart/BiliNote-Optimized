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
    /** cuDNN 9 / cuBLAS 12 预检是否通过 */
    precheck_ok?: boolean | null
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
}

export const getDeployStatus = async (): Promise<DeployStatus> => {
  return await request.get('/deploy_status')
}

