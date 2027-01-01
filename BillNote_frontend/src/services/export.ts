import request from '@/utils/request'

/**
 * 导出落盘（保存对话框选定路径后写入）：
 * - text  → .md（UTF-8 文本）
 * - data_url → .png（前端 html-to-image 产出的 data:image/png;base64,...）
 * 后端会校验绝对路径 / 目录存在 / 后缀白名单（.md / .png）/ 数据大小。
 */
export interface SaveExportPayload {
  target_path: string
  content?: string
  data_url?: string
}

export const saveExportFile = async (
  payload: SaveExportPayload,
): Promise<{ file_path: string; bytes: number }> => {
  const resp = await request.post('/export/save-file', payload, {
    suppressToast: true,
    timeout: 60000,
  })
  const body = resp as unknown as { code?: number; msg?: string; data?: any }
  if (body && typeof body === 'object' && 'code' in body && body.code !== 0) {
    throw Object.assign(new Error(body.msg || '保存失败'), { msg: body.msg })
  }
  return (body as any)?.data ?? resp
}
