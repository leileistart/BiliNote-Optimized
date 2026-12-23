import './App.css'
import { lazy, Suspense, useEffect } from 'react'
import { BrowserRouter, HashRouter, Navigate, Routes, Route, useLocation } from 'react-router-dom'
import { useTaskPolling } from '@/hooks/useTaskPolling.ts'
import { useCheckBackend } from '@/hooks/useCheckBackend.ts'
import { useWorkspaceBootstrap } from '@/hooks/useWorkspace.ts'
import { systemCheck } from '@/services/system.ts'
import BackendInitDialog from '@/components/BackendInitDialog'
import StartupBanner from '@/components/SystemDiagnostic/StartupBanner'
import BackendHealthIndicator from '@/components/BackendHealth/BackendHealthIndicator'
import Index from '@/pages/Index.tsx'
import { HomePage } from './pages/HomePage/Home.tsx'
import TaskDock from '@/components/TaskDock'

// 非首屏页面使用 React.lazy 按需加载
const Onboarding = lazy(() => import('@/pages/Onboarding'))
const SettingPage = lazy(() => import('./pages/SettingPage/index.tsx'))
const WorkbenchLayout = lazy(() => import('@/layouts/WorkbenchLayout.tsx'))
const InboxPage = lazy(() => import('@/pages/Workbench/Inbox.tsx'))
const QueuePage = lazy(() => import('@/pages/Workbench/Queue.tsx'))
const LibraryPage = lazy(() => import('@/pages/Workbench/Library.tsx'))
const DocumentDetailPage = lazy(() => import('@/pages/Workbench/DocumentDetail.tsx'))

// 首启引导标记：与 pages/Onboarding 的 ONBOARD_KEY 保持一致
const ONBOARD_KEY = 'bilinote-onboarded'

/**
 * 桌面端首启引导守卫：未完成 onboarding 时强制跳到 /onboarding。
 *
 * 必须放在 InitialLanding 之上 —— InitialLanding 在 <Routes> 外层，启动时若停在 `/`
 * 会直接 return <Navigate to="/inbox" />，那时 Routes 还没渲染，守卫根本不会执行。
 */
function OnboardingGuard({ children }: { children: React.ReactNode }) {
  const isTauri = typeof window !== 'undefined' && '__TAURI_INTERNALS__' in window
  // 仅在 Tauri 桌面端拦截；纯 web 端不打扰用户
  if (!isTauri) return <>{children}</>
  if (localStorage.getItem(ONBOARD_KEY) !== '1') return <Navigate to="/onboarding" replace />
  return <>{children}</>
}

/**
 * 启动落点：本次打开应用时如果停在 `/`（生成页），先落到工作台首页。
 *
 * 只在每个页面生命周期里生效一次：之后用户从切换里点「生成」回到 `/`、
 * 或用浏览器前进/后退回到 `/` 时都不会再被弹走，生成页仍然保留在 `/`。
 * Web 与桌面壳（HashRouter）共用这一套，保证两边默认落点一致。
 */
let landedThisLaunch = false

function InitialLanding({ children }: { children: React.ReactNode }) {
  const { pathname } = useLocation()
  useEffect(() => {
    landedThisLaunch = true
  }, [])
  // 首启优先于默认落点：没配好之前不要把人直接丢进收件箱
  if (!landedThisLaunch && pathname === '/') {
    const isTauri = typeof window !== 'undefined' && '__TAURI_INTERNALS__' in window
    if (isTauri && localStorage.getItem(ONBOARD_KEY) !== '1') {
      return <Navigate to="/onboarding" replace />
    }
    return <Navigate to="/inbox" replace />
  }
  return <>{children}</>
}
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
const BriefingPage = lazy(() => import('@/pages/BriefingPage'))
const NotFoundPage = lazy(() => import('@/pages/NotFoundPage'))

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

  // 后端已初始化，渲染主应用
  return (
    <>
      <StartupBanner />
      <BackendHealthIndicator />
      <Router>
        <InitialLanding>
          <Suspense fallback={<div className="flex h-full items-center justify-center">加载中…</div>}>
            <Routes>
              <Route path="/onboarding" element={<Onboarding />} />
              <Route path="/" element={<OnboardingGuard><Index /></OnboardingGuard>}>
                <Route index element={<HomePage />} />
                <Route element={<WorkbenchLayout />}>
                  <Route path="inbox" element={<InboxPage />} />
                  <Route path="queue" element={<QueuePage />} />
                  <Route path="library" element={<LibraryPage />} />
                  <Route path="library/:id" element={<DocumentDetailPage />} />
                  {/* 简报属于工作台：共用侧栏与「生成 / 工作台」切换 */}
                  <Route path="briefing" element={<BriefingPage />} />
                </Route>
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
                  <Route path="knowledge" element={<KnowledgePage />} />
                  <Route path="mobile-capture" element={<MobileCapturePage />} />
                  <Route path="desktop" element={<DesktopPage />} />
                  <Route path="monitor" element={<Monitor />}></Route>
                  <Route path="about" element={<AboutPage />}></Route>
                  <Route path="*" element={<NotFoundPage />} />
                </Route>
                <Route path="*" element={<NotFoundPage />} />
              </Route>
            </Routes>
          </Suspense>
          {/* 全局任务坞：任何页面右下角都能看到进行中 / 刚完成的任务 */}
          <TaskDock />
        </InitialLanding>
      </Router>
    </>
  )
}

export default App
