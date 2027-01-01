import { isDesktop } from '@/services/desktop'
import { exportDocx } from '@/services/versions'
import { saveExportFile } from '@/services/export'

/**
 * 统一导出落盘：所有导出（Markdown / Word / 海报 PNG）都走这一层。
 *
 * - 桌面端（Tauri）：先弹系统保存对话框让用户选位置 → 写文件到该路径 → 返回完整路径；
 *   用户取消对话框返回 null。
 * - Web 端：没有选位置能力，退回浏览器下载（默认落系统下载目录），并明确告知。
 */

export interface SavedExport {
  /** 落盘位置；viaBrowser=true 且为 md/png 时是建议文件名（浏览器自己决定下载目录） */
  file_path: string
  viaBrowser: boolean
  /** 实际展示用文件名 */
  file_name: string
}

const LAST_DIR_KEY = 'pageboy.export.lastDir'

function joiner(dir: string) {
  return dir.includes('\\') && !dir.includes('/') ? '\\' : '/'
}

function dirnameOf(p: string): string {
  const idx = Math.max(p.lastIndexOf('/'), p.lastIndexOf('\\'))
  return idx > 0 ? p.slice(0, idx) : ''
}

function basenameOf(p: string): string {
  const idx = Math.max(p.lastIndexOf('/'), p.lastIndexOf('\\'))
  return idx >= 0 ? p.slice(idx + 1) : p
}

function rememberDirOf(filePath: string) {
  const dir = dirnameOf(filePath)
  try {
    if (dir) localStorage.setItem(LAST_DIR_KEY, dir)
  } catch {
    /* 隐私模式禁用 localStorage 时忽略 */
  }
}

/** 弹原生保存对话框；返回绝对路径，用户取消返回 null；Web 端返回 undefined 表示不可用 */
async function pickSavePath(
  defaultName: string,
  filterName: string,
  extensions: string[],
): Promise<string | null | undefined> {
  if (!isDesktop) return undefined
  const { save } = await import('@tauri-apps/plugin-dialog')
  let defaultPath = defaultName
  try {
    const lastDir = localStorage.getItem(LAST_DIR_KEY)
    if (lastDir) defaultPath = `${lastDir}${joiner(lastDir)}${defaultName}`
  } catch {
    /* ignore */
  }
  const picked = await save({
    title: '选择保存位置',
    defaultPath,
    filters: [{ name: filterName, extensions }],
  })
  if (!picked) return null
  // 用户可能没带后缀，按所选类型补齐
  const ext = extensions[0]
  const hasExt = extensions.some(e => picked.toLowerCase().endsWith(`.${e.toLowerCase()}`))
  return hasExt ? picked : `${picked}.${ext}`
}

/** 浏览器下载兜底（锚点要挂到 DOM，objectURL 延迟回收，否则 WebView 偶发无反应） */
function browserDownload(filename: string, blob: Blob) {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  a.style.display = 'none'
  document.body.appendChild(a)
  a.click()
  document.body.removeChild(a)
  // 立即 revoke 会打断异步下载；给浏览器留足启动时间
  setTimeout(() => URL.revokeObjectURL(url), 30000)
}

export const exportFileToBrowser = (filename: string, blob: Blob) => {
  browserDownload(filename, blob)
}

/** 导出 Markdown 文本（笔记正文 / 原文） */
export async function exportMarkdownFile(
  defaultName: string,
  content: string,
): Promise<SavedExport | null> {
  const name = defaultName.endsWith('.md') ? defaultName : `${defaultName}.md`
  if (!isDesktop) {
    browserDownload(name, new Blob([content], { type: 'text/markdown;charset=utf-8' }))
    return { file_path: name, viaBrowser: true, file_name: name }
  }
  // 哪怕用户没改动任何东西也允许；取消对话框返回 null
  const picked = await pickSavePath(name, 'Markdown 文档', ['md'])
  if (!picked) return null
  const saved = await saveExportFile({ target_path: picked, content })
  rememberDirOf(saved.file_path)
  return { file_path: saved.file_path, viaBrowser: false, file_name: basenameOf(saved.file_path) }
}

/** 导出 Word（后端 python-docx 生成） */
export async function exportWordFile(
  documentId: string,
  defaultName: string,
): Promise<{ saved: SavedExport; missingScreenshots: string[] } | null> {
  const base = defaultName.toLowerCase().endsWith('.docx') ? defaultName : `${defaultName}.docx`
  if (!isDesktop) {
    // Web 端后端写到固定导出目录，只回传路径
    const result = await exportDocx(documentId)
    return {
      saved: { file_path: result.file_path, viaBrowser: true, file_name: basenameOf(result.file_path) },
      missingScreenshots: result.missing_screenshots || [],
    }
  }
  const picked = await pickSavePath(base, 'Word 文档', ['docx'])
  if (!picked) return null
  const result = await exportDocx(documentId, picked)
  rememberDirOf(result.file_path)
  return {
    saved: { file_path: result.file_path, viaBrowser: false, file_name: basenameOf(result.file_path) },
    missingScreenshots: result.missing_screenshots || [],
  }
}

/** 导出海报 PNG（前端已渲染成 dataURL） */
export async function exportPosterPng(
  defaultName: string,
  dataUrl: string,
): Promise<SavedExport | null> {
  const name = defaultName.toLowerCase().endsWith('.png') ? defaultName : `${defaultName}.png`
  if (!isDesktop) {
    const a = document.createElement('a')
    a.href = dataUrl
    a.download = name
    document.body.appendChild(a)
    a.click()
    document.body.removeChild(a)
    return { file_path: name, viaBrowser: true, file_name: name }
  }
  const picked = await pickSavePath(name, 'PNG 图片', ['png'])
  if (!picked) return null
  const saved = await saveExportFile({ target_path: picked, data_url: dataUrl })
  rememberDirOf(saved.file_path)
  return { file_path: saved.file_path, viaBrowser: false, file_name: basenameOf(saved.file_path) }
}

/** 用系统默认程序打开导出的文件（仅桌面端） */
export async function openExportedFile(path: string): Promise<void> {
  if (!isDesktop) return
  const { invoke } = await import('@tauri-apps/api/core')
  await invoke('open_exported_file', { path })
}

/** 在资源管理器中定位导出文件（仅桌面端） */
export async function revealExportedFile(path: string): Promise<void> {
  if (!isDesktop) return
  const { invoke } = await import('@tauri-apps/api/core')
  await invoke('reveal_in_explorer', { path })
}
