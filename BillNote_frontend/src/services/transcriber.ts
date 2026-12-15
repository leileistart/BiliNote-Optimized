import request from '@/utils/request'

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
  /** 安装版默认目录（%APPDATA%\BiliNote\models\whisper） */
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

/** 新增自定义模型映射（名称 → HF repo_id 或本地路径） */
export const addWhisperModel = async (data: { name: string; target: string }) => {
  return await request.post('/whisper_models', data)
}

/** 删除自定义模型映射（不会删除已下载的模型文件） */
export const deleteWhisperModel = async (name: string) => {
  return await request.delete(`/whisper_models/${encodeURIComponent(name)}`)
}
