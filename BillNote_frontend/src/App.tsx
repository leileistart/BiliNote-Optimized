import './App.css'
import { lazy, Suspense, useEffect } from 'react'
import { BrowserRouter, HashRouter, Navigate, Routes, Route } from 'react-router-dom'
import { useTaskPolling } from '@/hooks/useTaskPolling.ts'
import { useCheckBackend } from '@/hooks/useCheckBackend.ts'
import { useWorkspaceBootstrap } from '@/hooks/useWorkspace.ts'
import { systemCheck } from '@/services/system.ts'
import BackendInitDialog from '@/components/BackendInitDialog'
import StartupBanner from '@/components/SystemDiagnostic/StartupBanner'
import BackendHealthIndicator from '@/components/BackendHealth/BackendHealthIndicator'
import { STORAGE_KEYS } from '@/lib/brand'

// 非首屏页面使用 React.lazy 按需加载
const AppShell = lazy(() => import('@/layouts/AppShell.tsx'))
const Onboarding = lazy(() => import('@/pages/Onboarding'))
const SettingPage = lazy(() => import('./pages/SettingPage/index.tsx'))
const InboxPage = lazy(() => import('@/pages/Workbench/Inbox.tsx'))
const QueuePage = lazy(() => import('@/pages/Workbench/Queue.tsx'))
const LibraryPage = lazy(() => import('@/pages/Library/LibraryPage.tsx'))
const ReadingPage = lazy(() => import('@/pages/Reading/ReadingPage.tsx'))
const Model = lazy(() => import('@/pages/SettingPage/Model.tsx'))
const ProviderForm = lazy(() => import('@/components/Form/modelForm/Form.tsx'))
const AboutPage = lazy(() => import('@/pages/SettingPage/about.tsx'))
const Monitor = lazy(() => import('@/pages/SettingPage/Monitor.tsx'))
const DesktopPage = lazy(() => import('@/pages/SettingPage/Desktop.tsx'))
const Downloader = lazy(() => import('@/pages/SettingPage/Downloader.tsx'))
const DownloaderForm = lazy(() => import('@/components/Form/DownloaderForm/Form.tsx'))
const TranscriberPage = lazy(() => import('@/pages/SettingPage/transcriber.tsx'))
const KnowledgePage = lazy(() => import('@/pages/SettingPage/Knowledge.tsx'))
const MobileCapturePage = lazy(() => import('@/pages/SettingPage/MobileCapture.tsx'))
const PresetsPage = lazy(() => import('@/pages/SettingPage/Presets.tsx'))
const PushPage = lazy(() => import('@/pages/SettingPage/Push.tsx'))
const AgentPage = lazy(() => import('@/pages/SettingPage/Agent.tsx'))
const BriefingPage = lazy(() => import('@/pages/BriefingPage'))
const NotFoundPage = lazy(() => import('@/pages/NotFoundPage'))

// 首启引导标记：与 pages/Onboarding 的 ONBOARD_KEY 保持一致
const ONBOARD_KEY = STORAGE_KEYS.onboarded

/**
 * 桌面端首启引导守卫：未完成 onboarding 时强制跳到 /onboarding。
 *
 * 挂在应用骨架上，保证任何一级页面在首启时都先进引导。
 */
function OnboardingGuard({ children }: { children: React.ReactNode }) {
  const isTauri = typeof window !== 'undefined' && '__TAURI_INTERNALS__' in window
  // 仅在 Tauri 桌面端拦截；纯 web 端不打扰用户
  if (!isTauri) return <>{children}</>
  if (localStorage.getItem(ONBOARD_KEY) !== '1') return <Navigate to="/onboarding" replace />
  return <>{children}</>
}

function App() {
  useTaskPolling(3000) // 每 3 秒轮询一次
  const { loading, initialized, failed, lastError, retry } = useCheckBackend()
  // 后端就绪后再拉取工作台数据（任务 / 笔记库），避免启动期探测失败被误判为接口未合并
  useWorkspaceBootstrap(initialized)

  // 在后端初始化完成后执行系统检查
  useEffect(() => {
    if (initialized) {
      systemCheck()
    }
  }, [initialized])

  // 如果后端还未初始化，显示初始化对话框（loading 或 failed 都展示，由 dialog 内部决定渲染哪一态）
  if (!initialized) {
    return (
      <>
        <StartupBanner />
        <BackendInitDialog
          open={loading}
          failed={failed}
          lastError={lastError}
          onRetry={retry}
        />
      </>
    )
  }

  // 桌面端使用 HashRouter 避免刷新 404；Web 端继续使用 BrowserRouter
  const isTauri = typeof window !== 'undefined' && '__TAURI_INTERNALS__' in window
  const Router = isTauri ? HashRouter : BrowserRouter

  // 后端已初始化，渲染主应用。
  // 一级导航只有三项（读 / 笔记库 / 设置）：生成能力收敛在 /inbox，
  // 旧的「生成」页与「工作台」外壳不再挂路由，/ 直接落到生成页。
  return (
    <>
      <StartupBanner />
      <BackendHealthIndicator />
      <Router>
        <Suspense fallback={<div className="flex h-full items-center justify-center">加载中…</div>}>
          <Routes>
            <Route path="/onboarding" element={<Onboarding />} />
            <Route
              path="/"
              element={
                <OnboardingGuard>
                  <AppShell />
                </OnboardingGuard>
              }
            >
              <Route index element={<Navigate to="/inbox" replace />} />
              <Route path="inbox" element={<InboxPage />} />
              <Route path="queue" element={<QueuePage />} />
              <Route path="library" element={<LibraryPage />} />
              <Route path="library/:id" element={<ReadingPage />} />
              <Route path="briefing" element={<BriefingPage />} />
              <Route path="settings" element={<SettingPage />}>
                <Route index element={<Navigate to="model" replace />} />
                <Route path="model" element={<Model />}>
                  <Route path="new" element={<ProviderForm isCreate />} />
                  <Route path=":id" element={<ProviderForm />} />
                </Route>
                <Route path="download" element={<Downloader />}>
                  {/* 只进「下载配置」时右栏默认展示哔哩哔哩，避免整块空白 */}
                  <Route index element={<Navigate to="bilibili" replace />} />
                  <Route path=":id" element={<DownloaderForm />} />
                </Route>
                <Route path="transcriber" element={<TranscriberPage />} />
                <Route path="presets" element={<PresetsPage />} />
                <Route path="push" element={<PushPage />} />
                <Route path="knowledge" element={<KnowledgePage />} />
                <Route path="mobile-capture" element={<MobileCapturePage />} />
                <Route path="agent" element={<AgentPage />} />
                <Route path="desktop" element={<DesktopPage />} />
                <Route path="monitor" element={<Monitor />}></Route>
                <Route path="about" element={<AboutPage />}></Route>
                <Route path="*" element={<NotFoundPage />} />
              </Route>
              <Route path="*" element={<NotFoundPage />} />
            </Route>
          </Routes>
        </Suspense>
      </Router>
    </>
  )
}

export default App
