/**
 * 失败卡 / 历史列表共用的任务文案映射。
 *
 * 目标：同一套「卡在哪一步 / 发生了什么 / 为什么 / 已保留什么」在失败卡与历史列表里
 * 说同样的话，避免两处各写一份中文，出现「列表说转写失败、卡片说下载失败」。
 */
import type { Task, TaskArtifacts, TaskStatus } from '@/store/taskStore'

export type FailureStageKey = 'queued' | 'download' | 'transcribe' | 'summarize' | 'render' | 'unknown'

export const FAILURE_STAGE_LABEL: Record<FailureStageKey, string> = {
  queued: '排队等待',
  download: '下载',
  transcribe: '转写',
  summarize: '总结',
  render: '出稿',
  unknown: '处理中',
}

/** 各阶段「多久没进展算卡住」：转写 60s / 总结 90s / 下载 120s。 */
export const STALL_THRESHOLD_SECONDS: Record<FailureStageKey, number> = {
  queued: 180,
  download: 120,
  transcribe: 60,
  summarize: 90,
  render: 60,
  unknown: 120,
}

export type TaskTone = 'running' | 'success' | 'failed' | 'stalled'

/** 后端阶段 → 失败卡 / 列表共用的步骤。 */
const PHASE_TO_STAGE: Record<string, FailureStageKey> = {
  PENDING: 'queued',
  QUEUED: 'queued',
  RUNNING: 'queued',
  WAITING: 'queued',
  PARSING: 'download',
  DOWNLOADING: 'download',
  TRANSCRIBING: 'transcribe',
  SUMMARIZING: 'summarize',
  FORMATTING: 'summarize',
  SAVING: 'render',
}

const stageOfPhase = (phase?: string | null): FailureStageKey | null => {
  const key = String(phase || '').toUpperCase()
  return key ? PHASE_TO_STAGE[key] ?? null : null
}

export const isRunningStatus = (status?: string | null) =>
  status !== 'SUCCESS' && status !== 'FAILED' && status !== 'INTERRUPTED' && status !== 'CANCELLED'

export const isFailedStatus = (status?: string | null) =>
  status === 'FAILED' || status === 'INTERRUPTED' || status === 'CANCELLED'

/** 最后一个业务阶段：失败 / 中断时优先看后端 phase，其次看最后一条非终态日志。 */
export const resolveFailureStage = (
  task: Pick<Task, 'status' | 'failedPhase' | 'events'>
): FailureStageKey => {
  const explicit = stageOfPhase(task.failedPhase)
  if (explicit) return explicit

  const events = task.events || []
  for (let i = events.length - 1; i >= 0; i -= 1) {
    const phase = events[i]?.phase
    if (
      phase &&
      !['SUCCESS', 'FAILED', 'INTERRUPTED', 'CANCELLED'].includes(String(phase).toUpperCase())
    ) {
      const stage = stageOfPhase(phase)
      if (stage) return stage
    }
  }

  return stageOfPhase(task.status) ?? 'unknown'
}

/** 进行中任务当前所在阶段（卡住提示用）。 */
export const resolveRunningStage = (task: Pick<Task, 'status' | 'events'>): FailureStageKey => {
  const direct = stageOfPhase(task.status)
  if (direct) return direct
  const events = task.events || []
  for (let i = events.length - 1; i >= 0; i -= 1) {
    const stage = stageOfPhase(events[i]?.phase)
    if (stage) return stage
  }
  return 'unknown'
}

interface CodeCopy {
  what: string
  why: string
}

/**
 * 错误码 → 人话。后端 title/detail 已经比较友好，这里只补「更具体发生了什么 / 为什么」，
 * 拿不到时回退到后端文案，保证任何失败都有话可说。
 */
const CODE_COPY: Record<string, CodeCopy> = {
  platform_not_supported: {
    what: '链接的平台暂不支持',
    why: '当前链接不是 B 站 / YouTube / 抖音 / 快手 / 小红书 / 小宇宙，或链接格式不完整',
  },
  url_invalid: {
    what: '视频链接解析失败',
    why: '链接里没有可识别的视频 ID，可能少复制了一段或带了多余字符',
  },
  network_timeout: {
    what: '请求超时',
    why: '视频网站或模型接口在等待上限内没有返回，常见于网络慢、代理不稳定',
  },
  network_unreachable: {
    what: '连不上目标网站',
    why: '本机到视频平台或模型接口的网络被断开、被拦截，或代理不可用',
  },
  video_not_found: {
    what: '找不到这个视频',
    why: '视频可能已被删除、设为私密，或链接里的 ID 写错了',
  },
  subtitle_download_failed: {
    what: '字幕下载失败',
    why: '平台没有返回可用的字幕文件（可能需要登录 Cookie），已尝试切换语音转写',
  },
  subtitle_unavailable: {
    what: '该视频没有字幕',
    why: '平台未提供 CC 字幕文件，只能下载音频后做语音转写',
  },
  audio_download_failed: {
    what: '下载音频时中断',
    why: '平台没有返回可用的音频流，或文件在传输过程中断开',
  },
  video_download_failed: {
    what: '下载视频时中断',
    why: '截图 / 视频理解需要完整视频，但平台没有返回可用的视频流',
  },
  xhs_cookie_required: {
    what: '小红书需要登录凭证',
    why: '小红书视频必须带 Cookie 才能取流，当前还没有配置',
  },
  xhs_cookie_expired: {
    what: '小红书 Cookie 已失效',
    why: '请求被重定向到登录页，平台不再认可当前 Cookie',
  },
  xhs_risk_control: {
    what: '小红书风控拦截',
    why: '请求被判定为异常流量，常见于请求过快或当前网络 IP 被限制',
  },
  xhs_parse_failed: {
    what: '小红书内容解析失败',
    why: '链接指向的不是可解析的笔记，或页面结构已经变化',
  },
  xyz_parse_failed: {
    what: '小宇宙单集解析失败',
    why: '单集页面结构变化、链接失效，或该单集已经下架',
  },
  xyz_episode_required: {
    what: '需要单集链接',
    why: '小宇宙整档播客不支持整档转写，只能处理单集',
  },
  whisper_model_not_ready: {
    what: '转写模型还没准备好',
    why: '本地 Whisper 模型正在下载、损坏或被删除',
  },
  transcribe_failed: {
    what: '音频转写失败',
    why: '转写引擎处理音频时出错，可能是音频损坏、显存不足或运行库缺失',
  },
  audio_too_long_for_engine: {
    what: '音频超出转写引擎上限',
    why: '当前在线转写引擎对单个文件的大小 / 时长有限制',
  },
  llm_auth_failed: {
    what: '模型接口拒绝了请求',
    why: '模型供应商返回 401 / 403，API Key 无效或没有该模型权限',
  },
  llm_rate_limited: {
    what: '模型接口被限流',
    why: '短时间内请求过多（HTTP 429），免费模型更容易触发',
  },
  llm_model_unavailable: {
    what: '模型不可用',
    why: '供应商返回 404，模型可能已下架或临时维护',
  },
  llm_invalid_response: {
    what: '模型返回内容无法解析',
    why: '接口返回了截断或格式异常的内容，常见于免费模型被限流',
  },
  llm_quota_exceeded: {
    what: '模型额度用尽',
    why: '账户余额或免费额度已经用完',
  },
  llm_timeout: {
    what: '模型响应超时',
    why: '模型生成时间超过等待上限，视频过长或接口当前很慢',
  },
  llm_temperature_unsupported: {
    what: '模型不支持当前 temperature',
    why: '新模型只允许 temperature=1，传 0.7 会被拒绝',
  },
  disk_io_error: {
    what: '写文件失败',
    why: '保存笔记或缓存时磁盘读写出错，可能是磁盘满或目录没有权限',
  },
  database_error: {
    what: '写入任务记录失败',
    why: '数据库被锁或文件损坏，任务状态没能落库',
  },
  task_interrupted: {
    what: '任务被中断',
    why: '服务重启或结果文件缺失，任务状态是成功但结果已经读不到',
  },
  gpu_driver_missing: {
    what: '没有找到可用的 NVIDIA 驱动',
    why: '系统里没有 NVIDIA GPU 或驱动未安装，无法使用 GPU 转写',
  },
  gpu_driver_too_old: {
    what: '显卡驱动版本过旧',
    why: '当前驱动低于 CUDA 12 运行库要求的下限',
  },
  gpu_cuda_runtime_missing: {
    what: '缺少 CUDA 12 运行时',
    why: 'ctranslate2 看不到 CUDA 设备，通常是只装了 CPU 版或缺少运行库',
  },
  gpu_cudnn_missing: {
    what: '缺少 cuDNN 9',
    why: 'GPU 转写必需的 cuDNN 运行库没有找到',
  },
  gpu_cublas_missing: {
    what: '缺少 cuBLAS 12',
    why: 'GPU 转写必需的 cuBLAS 运行库没有找到',
  },
  gpu_vram_insufficient: {
    what: '显存不足',
    why: '显卡可用显存低于当前 Whisper 档位的最低要求',
  },
  gpu_probe_failed: {
    what: '显卡能力检测失败',
    why: '探测子进程超时、崩溃或被安全软件拦截',
  },
  gpu_runtime_crashed: {
    what: 'GPU 转写曾发生原生崩溃',
    why: '为避免反复崩溃，后端在冷却期内自动改用 CPU',
  },
  gpu_safe_mode: {
    what: 'GPU 已进入安全模式',
    why: '上次运行未正常退出，本次自动关闭 GPU 加速',
  },
  unknown: {
    what: '任务没能完成',
    why: '后端没有识别出具体原因，可以点重试再跑一次',
  },
}

/** 错误码兜底推断阶段：老任务的状态文件没有 phase 时，也能说清卡在哪一步。 */
const CODE_STAGE: Record<string, FailureStageKey> = {
  platform_not_supported: 'download',
  url_invalid: 'download',
  network_timeout: 'download',
  network_unreachable: 'download',
  video_not_found: 'download',
  subtitle_download_failed: 'download',
  subtitle_unavailable: 'download',
  audio_download_failed: 'download',
  video_download_failed: 'download',
  xhs_cookie_required: 'download',
  xhs_cookie_expired: 'download',
  xhs_risk_control: 'download',
  xhs_parse_failed: 'download',
  xyz_parse_failed: 'download',
  xyz_episode_required: 'download',
  whisper_model_not_ready: 'transcribe',
  transcribe_failed: 'transcribe',
  audio_too_long_for_engine: 'transcribe',
  llm_auth_failed: 'summarize',
  llm_rate_limited: 'summarize',
  llm_model_unavailable: 'summarize',
  llm_invalid_response: 'summarize',
  llm_quota_exceeded: 'summarize',
  llm_timeout: 'summarize',
  llm_temperature_unsupported: 'summarize',
  disk_io_error: 'render',
  database_error: 'render',
  task_interrupted: 'render',
  gpu_driver_missing: 'transcribe',
  gpu_driver_too_old: 'transcribe',
  gpu_cuda_runtime_missing: 'transcribe',
  gpu_cudnn_missing: 'transcribe',
  gpu_cublas_missing: 'transcribe',
  gpu_vram_insufficient: 'transcribe',
  gpu_probe_failed: 'transcribe',
  gpu_runtime_crashed: 'transcribe',
  gpu_safe_mode: 'transcribe',
}

export interface FailureCopy {
  stage: FailureStageKey
  stageLabel: string
  what: string
  why: string
  hint: string
  code: string | null
}

export const getFailureCopy = (task: Task): FailureCopy => {
  const code = task.code || null
  const resolved = resolveFailureStage(task)
  const stage =
    resolved === 'unknown' && code && CODE_STAGE[code] ? CODE_STAGE[code] : resolved
  const mapped = code ? CODE_COPY[code] : undefined
  return {
    stage,
    stageLabel: FAILURE_STAGE_LABEL[stage],
    what: mapped?.what || task.errorTitle || '任务没有生成成功',
    why: mapped?.why || task.errorDetail || '后端没有返回更具体的原因',
    hint: task.errorSuggestion || '可以先复用已产出的内容继续；仍然失败再从头重来',
    code,
  }
}

/** 历史列表用的一行失败原因，与失败卡共用同一套文案。 */
export const getFailureSummary = (task: Task) => {
  const copy = getFailureCopy(task)
  return `${copy.what}：${copy.why}`
}

export interface ArtifactItem {
  key: string
  label: string
}

/** 「已经保留了什么」：只列真实存在、重试时会被复用的产物。 */
export const listRetainedArtifacts = (artifacts?: TaskArtifacts | null): ArtifactItem[] => {
  if (!artifacts) return []
  const items: ArtifactItem[] = []
  if (artifacts.audio) items.push({ key: 'audio', label: '已下载的音频文件' })
  if (artifacts.transcript) {
    const segments = artifacts.transcript_segments || 0
    items.push({
      key: 'transcript',
      label: segments > 1 ? `已转写的文字（${segments} 段）` : '已转写的文字',
    })
  }
  if (artifacts.chapters > 0) {
    items.push({ key: 'chapters', label: `已生成的章节卡（${artifacts.chapters} 张）` })
  }
  if (artifacts.draft) items.push({ key: 'draft', label: '已生成的笔记草稿' })
  if (artifacts.result) items.push({ key: 'result', label: '已保存的笔记结果' })
  return items
}

/** 主按钮：能复用转写文本就复用；只有音频就复用音频；都没有则直接 CPU 重跑。 */
export const getResumeAction = (artifacts?: TaskArtifacts | null) => {
  if (artifacts?.transcript) {
    // 已有完整转写文本：下一步只需重新总结，不需要再碰转写引擎，也就不必强制 CPU
    return { label: '复用已转写内容继续', forceCpu: false, fresh: false }
  }
  if (artifacts?.audio) {
    return { label: '复用已下载音频，用 CPU 继续', forceCpu: true, fresh: false }
  }
  return { label: '用 CPU 继续重试', forceCpu: true, fresh: false }
}

const RUNNING_LABEL: Record<string, string> = {
  PENDING: '排队中',
  RUNNING: '排队中',
  PARSING: '解析中',
  DOWNLOADING: '下载中',
  TRANSCRIBING: '转写中',
  SUMMARIZING: '总结中',
  FORMATTING: '总结中',
  SAVING: '保存中',
}

/** 历史列表徽标：失败 / 中断 / 进行中 / 完成共用同一套状态文案。 */
export const getTaskStatusMeta = (task: Task) => {
  if (task.status === 'SUCCESS') return { label: '已完成', tone: 'success' as TaskTone }
  if (task.status === 'INTERRUPTED') return { label: '已中断', tone: 'failed' as TaskTone }
  if (task.status === 'FAILED') return { label: '失败', tone: 'failed' as TaskTone }
  if (task.status === 'CANCELLED') return { label: '已取消', tone: 'failed' as TaskTone }
  return {
    label: RUNNING_LABEL[task.status as TaskStatus] ?? '处理中',
    tone: 'running' as TaskTone,
  }
}

export interface StallState {
  stage: FailureStageKey
  stageLabel: string
  seconds: number
  threshold: number
  /** 判定依据（最近一次心跳时间），用于「继续等」后不在同一段停滞上反复提示 */
  anchor: string
}

const lastHeartbeat = (task: Task): string | null => {
  if (task.lastProgressAt) return task.lastProgressAt
  const events = task.events || []
  for (let i = events.length - 1; i >= 0; i -= 1) {
    if (events[i]?.ts) return events[i].ts as string
  }
  return null
}

/** 分阶段卡住检测：转写 60s / 总结 90s / 下载 120s 无进展。 */
export const getStallState = (task: Task, now = Date.now()): StallState | null => {
  if (!isRunningStatus(task.status)) return null
  const anchor = lastHeartbeat(task)
  if (!anchor) return null
  const time = new Date(anchor).getTime()
  if (Number.isNaN(time)) return null

  const stage = resolveRunningStage(task)
  const threshold = STALL_THRESHOLD_SECONDS[stage] ?? 120
  const seconds = Math.max(0, Math.floor((now - time) / 1000))
  if (seconds < threshold) return null
  return { stage, stageLabel: FAILURE_STAGE_LABEL[stage], seconds, threshold, anchor }
}

/** 秒数说成人话：45 秒 / 2 分 05 秒。 */
export const formatElapsed = (seconds: number) => {
  if (seconds < 60) return `${seconds} 秒`
  const m = Math.floor(seconds / 60)
  const s = seconds % 60
  return `${m} 分 ${s.toString().padStart(2, '0')} 秒`
}
