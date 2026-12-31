import request from '@/utils/request'

/** FR-29：文档版本历史。后端 /api/library/documents/{id}/versions。 */

export interface DocumentVersionItem {
  version_no: number
  meta: Record<string, any>
  created_at: string | null
}

export interface DocumentVersionDetail extends DocumentVersionItem {
  content_md: string
}

const unwrap = (resp: any) => {
  const body = resp?.data ?? resp
  if (body && typeof body === 'object' && 'code' in body) {
    if (body.code !== 0) throw Object.assign(new Error(body.msg || '请求失败'), { msg: body.msg })
    return body.data
  }
  return body
}

export const listVersions = async (documentId: string): Promise<DocumentVersionItem[]> => {
  const data = await unwrap(
    await request.get(`/library/documents/${documentId}/versions`, { suppressToast: true }),
  )
  return data?.items || []
}

export const getVersion = async (documentId: string, versionNo: number): Promise<DocumentVersionDetail> => {
  return unwrap(
    await request.get(`/library/documents/${documentId}/versions/${versionNo}`, { suppressToast: true }),
  )
}

/** 回滚：旧版内容写为当前 + 新增一个版本，返回 {version_no} */
export const activateVersion = async (
  documentId: string,
  versionNo: number,
): Promise<{ version_no: number; restored_from: number }> => {
  return unwrap(
    await request.post(
      `/library/documents/${documentId}/versions/${versionNo}/activate`,
      {},
      { suppressToast: true },
    ),
  )
}

/** FR-28：导出 Word。后端生成 .docx 并返回本地文件路径。 */
export const exportDocx = async (
  documentId: string,
): Promise<{ file_path: string; missing_screenshots: string[] }> => {
  return unwrap(
    await request.post('/library/export/docx', { document_id: documentId }, { suppressToast: true }),
  )
}
