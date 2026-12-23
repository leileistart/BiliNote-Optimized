import type { Settings } from './types'

export const DEFAULT_BACKEND_URL = 'http://localhost:8483'

export const DEFAULT_SETTINGS: Settings = {
  backendUrl: DEFAULT_BACKEND_URL,
  providerId: '',
  modelName: '',
  quality: 'medium',
  formats: ['toc', 'summary'],
  screenshot: false,
  link: false,
  style: 'minimal',
  extras: '',
  video_understanding: false,
  video_interval: 6,
  grid_size: [2, 2],
}

export const MAX_TASKS = 30

export const SETTINGS_KEY = 'pageboy-settings'
export const TASKS_KEY = 'pageboy-tasks'
// 旧键仍读：升级前配好的后端地址与模型不用重填
export const LEGACY_SETTINGS_KEY = 'bilinote-settings'
export const LEGACY_TASKS_KEY = 'bilinote-tasks'
