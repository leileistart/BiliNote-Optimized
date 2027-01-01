/** 飞书快捷粘贴解析：从一段混合文本里识别 App ID / App Secret / 文件夹链接。 */

export interface FeishuPasteResult {
  app_id?: string
  app_secret?: string
  folder_url?: string
}

export function parseFeishuPaste(text: string): FeishuPasteResult {
  const out: FeishuPasteResult = {}
  const src = text || ''
  const id = src.match(/cli_[A-Za-z0-9]{8,}/)
  if (id) out.app_id = id[0]
  const folder = src.match(/https?:\/\/[^\s"'<>]+\/folder\/[A-Za-z0-9]+[^\s"'<>]*/)
  if (folder) out.folder_url = folder[0]
  // App Secret 是 32 位字母数字串；排除已识别的 cli_ App ID 与链接里的片段
  const rest = src.replace(/cli_[A-Za-z0-9]{8,}/g, ' ').replace(/https?:\/\/\S+/g, ' ')
  const sec = rest.match(/\b[A-Za-z0-9]{32}\b/)
  if (sec) out.app_secret = sec[0]
  return out
}
