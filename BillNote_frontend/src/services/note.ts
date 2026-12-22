import request from '@/utils/request'
import toast from 'react-hot-toast'

export const generateNote = async (data: {
  video_url: string
  platform: string
  quality: string
  model_name: string
  provider_id: string
  task_id?: string
  format: Array<string>
  /** 内容形态：video / audio / images；小红书可传 null 由后端识别 */
  note_type?: string | null
  /** 笔记类型 / 深度（P1） */
  note_style_type?: string
  note_depth?: string
  /** 旧字段：仅历史兼容，新请求应使用 note_style_type / note_depth */
  style?: string
  extras?: string
  video_understand?: boolean
  video_interval?: number
  grid_size: Array<number>
  /** 失败卡重试：用 CPU 继续（后端仅在本地 Whisper 引擎生效） */
  force_cpu?: boolean
  /** 失败卡重试：从头重来（后端会清掉音频 / 转写 / 草稿缓存） */
  fresh?: boolean
  /** 单任务转写引擎；空 / 不传 = 跟随全局「音频转写配置」 */
  transcriber_type?: string
  /** 单任务 whisper 模型档位（tiny/base/small/medium/large...） */
  whisper_model_size?: string
  /** 单任务转写设备：auto（默认）/ cpu / cuda */
  whisper_device?: 'auto' | 'cpu' | 'cuda'
  /** 转写语言：auto（默认）/ zh / en / ja ... */
  language?: string
}) => {
  try {
    const response = await request.post('/generate_note', data, { suppressToast: true })
    toast.success('笔记生成任务已提交！')
    return response
  } catch (e: any) {
    // 拦截器已弹错误 toast，这里不重复弹
    throw e
  }
}

export const delete_task = async ({ video_id, platform }) => {
  try {
    const data = {
      video_id,
      platform,
    }
    const res = await request.post('/delete_task', data)
    toast.success('任务已成功删除')
    return res
  } catch (e) {
    // 拦截器已弹错误 toast，这里不重复弹
    console.error('删除任务失败:', e)
    throw e
  }
}

export const get_task_status = async (task_id: string): Promise<any> => {
  // 用 suppressToast：任务失败/进行中属于"预期内"的状态，不该由拦截器弹 toast
  // （尤其不能弹后端的原始英文异常）。错误展示统一交给进度面板的一行中文提示。
  return await request.get('/task_status/' + task_id, { suppressToast: true })
}

/** 只重跑书面原文，不重新生成总结 */
export const retryVerbatim = async (taskId: string): Promise<any> => {
  return await request.post(
    `/tasks/${encodeURIComponent(taskId)}/retry_verbatim`,
    undefined,
    { suppressToast: true },
  )
}
