import axios from 'axios'
import toast from 'react-hot-toast'

// 上传走独立 axios 实例，不复用 utils/request 的全局实例：
// 全局实例超时 10s，而本地上传一个几百兆的视频远超 10s，
// 复用会导致「传到一半被 axios 主动 abort」，用户只看到一句网络错误。
const baseURL = import.meta.env.VITE_API_BASE_URL

export const uploadClient = axios.create({
  baseURL: baseURL || '/api',
  timeout: 0, // 0 = 不超时；上传耗时不可预知，取消交给 AbortSignal
})

export interface UploadOptions {
  signal?: AbortSignal
  /** 上传百分比 0-100 */
  onProgress?: (percent: number) => void
}

/** 把各种 axios 错误统一成一句中文，避免把英文堆栈抛给用户 */
const toMessage = (err: any): string => {
  const res = err?.response?.data
  if (res?.msg) return res.msg
  if (err?.code === 'ERR_NETWORK') return '网络中断，上传失败'
  if (err?.message) return `上传失败：${err.message}`
  return '上传失败，请重试'
}

export const isUploadCanceled = (err: any) =>
  axios.isCancel(err) || err?.code === 'ERR_CANCELED' || err?.name === 'AbortError'

export const uploadFile = async (formData: FormData, options?: UploadOptions) => {
  try {
    const res = await uploadClient.post('/upload', formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
      signal: options?.signal,
      onUploadProgress: e => {
        if (!options?.onProgress) return
        // 部分环境拿不到 total，拿不到就停在 99%，避免假装已完成
        const total = e.total || 0
        const percent = total > 0
          ? Math.min(99, Math.round((e.loaded / total) * 100))
          : 99
        options.onProgress(percent)
      },
    })

    const body = res.data
    if (body?.code === 0 && body?.data?.url) {
      options?.onProgress?.(100)
      return body.data as { url: string }
    }
    const msg = body?.msg || '上传失败，请重试'
    toast.error(msg)
    throw new Error(msg)
  }
  catch (err: any) {
    // 用户主动取消不算错误，不弹 toast
    if (isUploadCanceled(err)) throw err
    // 业务分支已提示过的错误不再重复弹
    if (typeof err?.message === 'string' && err.message.startsWith('上传失败')) throw err
    toast.error(toMessage(err))
    throw err
  }
}
