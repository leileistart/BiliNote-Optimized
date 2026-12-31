import request from '@/utils/request'

/** FR-25：合集（笔记库分组）。后端 /api/library/collections。 */

export interface LibraryCollection {
  id: number
  name: string
  description?: string | null
  document_count?: number
  created_at?: string
  updated_at?: string
}

const unwrap = (resp: any) => {
  const body = resp?.data ?? resp
  if (body && typeof body === 'object' && 'code' in body) {
    if (body.code !== 0) throw Object.assign(new Error(body.msg || '请求失败'), { msg: body.msg })
    return body.data
  }
  return body
}

export const listCollections = async (): Promise<LibraryCollection[]> => {
  const data = await unwrap(await request.get('/library/collections', { suppressToast: true }))
  return data?.items || []
}

export const createCollection = async (name: string, description?: string): Promise<LibraryCollection> => {
  return unwrap(await request.post('/library/collections', { name, description }, { suppressToast: true }))
}

export const updateCollection = async (
  id: number,
  payload: { name?: string; description?: string },
): Promise<LibraryCollection> => {
  return unwrap(await request.patch(`/library/collections/${id}`, payload, { suppressToast: true }))
}

/** 删除合集：只解除归类，不删笔记 */
export const deleteCollection = async (id: number): Promise<void> => {
  await unwrap(await request.delete(`/library/collections/${id}`, { suppressToast: true }))
}

/** 更新文档归属合集：传完整 id 列表（整表替换语义），[] 表示清空 */
export const setDocumentCollections = async (documentId: string, collectionIds: number[]): Promise<void> => {
  await unwrap(
    await request.patch(
      `/library/documents/${documentId}`,
      { collection_ids: collectionIds },
      { suppressToast: true },
    ),
  )
}
