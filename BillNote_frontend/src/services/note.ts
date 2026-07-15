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
  style: string
  extras?: string
  video_understand?: boolean
  video_interval?: number
  grid_size: Array<number>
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

export const get_task_status = async (task_id: string) => {
  // 拦截器已处理错误 toast，这里直接透传
  return await request.get('/task_status/' + task_id)
}
