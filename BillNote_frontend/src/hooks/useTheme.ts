import { useCallback, useEffect, useState } from 'react'
import { STORAGE_KEYS } from '@/lib/brand'

export type Theme = 'light' | 'dark'

const STORAGE_KEY = STORAGE_KEYS.theme

function getInitialTheme(): Theme {
  if (typeof window === 'undefined') return 'light'
  const saved = localStorage.getItem(STORAGE_KEY)
  if (saved === 'light' || saved === 'dark') return saved
  // 未手动设置时跟随系统偏好
  const prefersDark = window.matchMedia('(prefers-color-scheme: dark)').matches
  return prefersDark ? 'dark' : 'light'
}

function applyTheme(theme: Theme) {
  const root = document.documentElement
  if (theme === 'dark') {
    root.classList.add('dark')
    root.style.colorScheme = 'dark'
  } else {
    root.classList.remove('dark')
    root.style.colorScheme = 'light'
  }
}

// 模块加载时立即应用一次，避免首屏浅色闪烁
applyTheme(getInitialTheme())

export function useTheme() {
  const [theme, setTheme] = useState<Theme>(getInitialTheme())

  useEffect(() => {
    applyTheme(theme)
    localStorage.setItem(STORAGE_KEY, theme)
  }, [theme])

  const toggleTheme = useCallback(() => {
    setTheme(prev => (prev === 'dark' ? 'light' : 'dark'))
  }, [])

  return { theme, toggleTheme, setTheme }
}

/**
 * 只读当前是否暗色：代码高亮、图片等需要跟随 <html class="dark"> 的组件用。
 * 监听 class 变化而不是使用 useTheme，避免页面上多个 ThemeToggle 各持一份状态。
 */
export function useIsDark() {
  const [isDark, setIsDark] = useState(
    () => typeof document !== 'undefined' && document.documentElement.classList.contains('dark'),
  )

  useEffect(() => {
    const root = document.documentElement
    const observer = new MutationObserver(() => setIsDark(root.classList.contains('dark')))
    observer.observe(root, { attributes: true, attributeFilter: ['class'] })
    return () => observer.disconnect()
  }, [])

  return isDark
}
