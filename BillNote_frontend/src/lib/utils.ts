import { clsx, type ClassValue } from 'clsx'
import { twMerge } from 'tailwind-merge'

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs))
}

/**
 * 把任意标题变成安全的下载文件名。
 *
 * 视频标题里常见 `/ \ : * ? " < > |` 与控制字符，直接拼进 a[download] 会被浏览器
 * 截断或改名，甚至在部分系统上落成非法路径。这里统一替换成下划线，并去掉首尾空白
 * 与点号（Windows 不允许文件名以点结尾）。
 */
export function safeFileName(raw: string | undefined | null, fallback = 'note'): string {
  const cleaned = String(raw ?? '')
    // eslint-disable-next-line no-control-regex
    .replace(/[\u0000-\u001f\u007f]/g, '')
    .replace(/[\\/:*?"<>|]/g, '_')
    .replace(/\s+/g, ' ')
    .trim()
    .replace(/^\.+|\.+$/g, '')
    .slice(0, 120)
    .trim()
  return cleaned || fallback
}
