import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './lib/brandMigrate' // 副作用：先把旧版 bilinote-* 本地存储键迁到 pageboy-*，必须排在最前
import './index.css'
import './hooks/useTheme' // 副作用：在首屏渲染前应用已保存/系统的主题，避免闪烁
import App from './App.tsx'
import RootLayout from './layouts/RootLayout.tsx'
createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <RootLayout>
      <App />
    </RootLayout>
  </StrictMode>
)
