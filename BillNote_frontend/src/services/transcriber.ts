import request from '@/utils/request'

/** CUDA 运行库（cuDNN 9 / cuBLAS 12）预检结果（后端 app/utils/cuda_runtime.py） */
export interface GpuPrecheck {
  /** 是否做了 DLL 级检查（仅 Windows；其它平台按 ctranslate2 能否看到 GPU 判断） */
  supported: boolean
  /** ctranslate2 / torch 是否探测到 NVIDIA GPU */
  cuda_available: boolean
  /** 是否可安全使用 GPU（DLL 齐全 + 有 GPU） */
  ok: boolean
  /** 缺失的必需 DLL */
  missing: string[]
  /** 缺失的可选 DLL（只提示，不阻断 GPU） */
  optional_missing: string[]
  loaded: { name: string; path: string | null }[]
  /** 检查过的 DLL 目录（含随包 _internal 与系统路径） */
  search_dirs: { path: string; source: string; exists: boolean }[]
  reason: string
}

/** 实际转写设备：WHISPER_DEVICE=auto|cpu|cuda，缺库时 auto 会自动回退 CPU */
export interface WhisperDeviceStatus {
  mode: 'auto' | 'cpu' | 'cuda'
  device: 'cuda' | 'cpu'
  /** 中文原因：为什么用 GPU / 为什么回退 CPU */
  reason: string
  /** 设备类错误码（gpu_cudnn_missing / gpu_safe_mode 等），与 /system_capabilities 同源 */
  reason_code?: string
  /** 强制 cuda 但预检失败（此时不会转写，接口给出可读错误） */
  forced_cuda_failed: boolean
  precheck: GpuPrecheck
}

export interface TranscriberConfig {
  transcriber_type: string
  whisper_model_size: string
  available_types: { value: string; label: string }[]
  whisper_model_sizes: string[]
  /** 内置模型映射：size → HF repo_id */
  whisper_builtin_models?: Record<string, string>
  /** 用户自定义模型映射：名称 → HF repo_id 或本地路径 */
  whisper_custom_models?: Record<string, string>
  mlx_whisper_available: boolean
  /** 当前实际设备 + 预检结果（老版本后端没有该字段） */
  device?: WhisperDeviceStatus
}

export interface ModelStatus {
  model_size: string
  downloaded: boolean
  downloading: boolean
  /** 后台下载失败（仓库 404、网络中断、本地路径缺 model.bin 等）。后端从此字段透传 */
  failed?: boolean
  /** 下载失败时的原因（仅 failed 时存在），用于前端提示 */
  error?: string
}

export interface ModelsStatusResponse {
  whisper: ModelStatus[]
  mlx_whisper: ModelStatus[]
  mlx_available: boolean
}

export const getTranscriberConfig = async (): Promise<TranscriberConfig> => {
  return await request.get('/transcriber_config')
}

export interface GpuRuntimeResponse {
  /** 当前实际设备 + 预检结果 */
  device: WhisperDeviceStatus
  /** 后端要求的 DLL 名（用于提示用户要放哪些文件） */
  required_dlls: string[]
  /** 安装指引（复制到 _internal\cudnn\bin / 加入 PATH） */
  hint: string
}

/** 检测 GPU 转写运行库（cuDNN 9 / cuBLAS 12）。refresh=true 绕过后端缓存重新探测 */
export const getGpuRuntime = async (refresh = false): Promise<GpuRuntimeResponse> => {
  return await request.get(`/gpu_runtime${refresh ? '?refresh=true' : ''}`)
}

export const updateTranscriberConfig = async (data: {
  transcriber_type: string
  whisper_model_size?: string
}) => {
  return await request.post('/transcriber_config', data)
}

export const getModelsStatus = async (): Promise<ModelsStatusResponse> => {
  return await request.get('/transcriber_models_status')
}

export const downloadModel = async (data: {
  model_size: string
  transcriber_type?: string
}) => {
  return await request.post('/transcriber_download', data)
}

export interface WhisperModelsResponse {
  builtin: Record<string, string>
  custom: Record<string, string>
}

/** 本地模型目录扫描到的单个模型（后端 app/transcriber/whisper_local_models.py） */
export interface LocalWhisperModel {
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

export interface WhisperLocalModelsResponse {
  /** 用户在设置页填写的目录（空表示走默认/环境变量） */
  configured_dir: string
  /** WHISPER_MODEL_DIR 环境变量 */
  env_dir: string
  /** 安装版默认目录（%APPDATA%\Pageboy\models\whisper；旧版 BiliNote 目录仍会沿用） */
  default_dir: string
  effective_dir: string
  search_dirs: { path: string; exists: boolean }[]
  models: LocalWhisperModel[]
  /** 名称 → 本地路径（仅 complete 的） */
  resolved: Record<string, string>
}

/** 列出「本地模型目录」的实际检查路径与检测到的模型 */
export const getWhisperLocalModels = async (): Promise<WhisperLocalModelsResponse> => {
  return await request.get('/whisper_local_models')
}

/** 保存「本地模型目录」（空字符串 = 恢复默认），保存后立即重扫 */
export const setWhisperLocalModelDir = async (
  model_dir: string,
): Promise<WhisperLocalModelsResponse> => {
  return await request.post('/whisper_local_models', { model_dir })
}

/** 列出内置 + 自定义 whisper 模型映射 */
export const listWhisperModels = async (): Promise<WhisperModelsResponse> => {
  return await request.get('/whisper_models')
}

/* ---------------- GPU 加速包：在线下载 ---------------- */

export interface GpuPackSource {
  url: string | null
  sha256: string | null
  size_hint_mb?: number | null
  version?: string | null
  /** 后端是否认为可以自动下载（https 直链） */
  available: boolean
}

export type GpuPackDownloadState =
  | 'idle'
  | 'downloading'
  | 'verifying'
  | 'installing'
  | 'done'
  | 'failed'
  | 'cancelled'

export interface GpuPackDownloadStatus {
  state: GpuPackDownloadState
  downloaded_bytes: number
  total_bytes: number
  percent: number
  /** no_source / unsupported_url / network / checksum / archive / permission / disk / cancelled */
  error_code: string
  error: string
  installed: string[]
  started_at?: number | null
  finished_at?: number | null
  active: boolean
  source: GpuPackSource
}

export const getGpuPack = async () => {
  return await request.get('/gpu_pack')
}

export const getGpuPackDownloadStatus = async (): Promise<GpuPackDownloadStatus> => {
  return await request.get('/gpu_pack/download_status')
}

export const startGpuPackDownload = async (): Promise<GpuPackDownloadStatus> => {
  return await request.post('/gpu_pack/download')
}

export const cancelGpuPackDownload = async (): Promise<GpuPackDownloadStatus> => {
  return await request.post('/gpu_pack/download_cancel')
}

export const resetGpuPackDownload = async (): Promise<GpuPackDownloadStatus> => {
  return await request.post('/gpu_pack/download_reset')
}

/** 新增自定义模型映射（名称 → HF repo_id 或本地路径） */
export const addWhisperModel = async (data: { name: string; target: string }) => {
  return await request.post('/whisper_models', data)
}

/** 删除自定义模型映射（不会删除已下载的模型文件） */
export const deleteWhisperModel = async (name: string) => {
  return await request.delete(`/whisper_models/${encodeURIComponent(name)}`)
}
