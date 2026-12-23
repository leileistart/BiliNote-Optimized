import { useCallback, useEffect, useState } from 'react'
import type { KeyboardEvent as ReactKeyboardEvent } from 'react'
import { useNavigate } from 'react-router-dom'
import { addProvider, addModel, testConnection, getProviderList, updateProviderById } from '@/services/model'
import { updateTranscriberConfig, downloadModel } from '@/services/transcriber'
import {
  checkBackendEnvironment,
  isDesktop,
  openExternalUrl,
  openInstallDirectory,
  restartBackendSidecar,
} from '@/services/desktop'
import logo from '@/assets/icon.svg'
import { Input } from '@/components/ui/input'
import { STORAGE_KEYS } from '@/lib/brand'

// 后端 R.error / ProviderError 的形状是 { code, msg, data }，没有 .message。
// 直接 ${e} 会渲染成 [object Object]，这里统一抽取可读文案。
function errText(e: any): string {
  if (!e) return '未知错误'
  if (typeof e === 'string') return e
  return e.msg || e.message || JSON.stringify(e)
}

// 桌面端首启 3 步引导。完成后写 localStorage(STORAGE_KEYS.onboarded) = '1'，路由守卫不再拦。
//
// 1. 模型供应商（填一个 OpenAI 兼容供应商 + 模型名，可稍后设置）
// 2. 转写引擎（推荐在线引擎，避免本地模型下载坑；可跳过用默认）
// 3. （可选）Cookie 同步说明（仅当用户关注 B 站等需要登录态的平台时）
//
// 后端连通性由 App 层的 BackendInitDialog 负责（未就绪时根本渲染不到这里），
// 所以这里不再单列一步，只在转写步骤里展示 FFmpeg 环境检查。

const ONBOARD_KEY = STORAGE_KEYS.onboarded
const FFMPEG_DOWNLOAD_PAGE = 'https://www.gyan.dev/ffmpeg/builds/'
/** 本地引擎的默认档位：medium 精度够用，不再静默降级到精度最低的 tiny */
const DEFAULT_LOCAL_MODEL_SIZE = 'medium'

export function isOnboarded(): boolean {
  return localStorage.getItem(ONBOARD_KEY) === '1'
}

function markOnboarded() {
  localStorage.setItem(ONBOARD_KEY, '1')
}

type FfmpegState = { available: boolean; path: string | null } | null

const Onboarding = () => {
  const navigate = useNavigate()
  const [step, setStep] = useState(1)
  const [error, setError] = useState('')

  // step 1
  const [providerName, setProviderName] = useState('OpenAI')
  const [apiKey, setApiKey] = useState('')
  const [baseUrl, setBaseUrl] = useState('https://api.openai.com/v1')
  const [modelName, setModelName] = useState('gpt-4o-mini')
  const [savingProvider, setSavingProvider] = useState(false)

  // step 2
  const [transcriberType, setTranscriberType] = useState<string>('groq')
  const [savingTranscriber, setSavingTranscriber] = useState(false)
  const [ffmpeg, setFfmpeg] = useState<FfmpegState>(null)
  const [checkingFfmpeg, setCheckingFfmpeg] = useState(false)
  const [ffmpegNotice, setFfmpegNotice] = useState('')

  function next() {
    setError('')
    setStep(s => Math.min(3, s + 1))
  }
  function prev() {
    setError('')
    setStep(s => Math.max(1, s - 1))
  }

  // FFmpeg 环境检查：安装包在 CI 里会把 ffmpeg.exe 放进 <安装目录>\ffmpeg，
  // 没随包时这里给出中文提示 + 下载页 + 打开安装目录 + 重新检测。
  const refreshFfmpeg = useCallback(async (restartIfReady = false): Promise<boolean> => {
    if (!isDesktop) return false
    setCheckingFfmpeg(true)
    setFfmpegNotice('')
    try {
      const prevAvailable = ffmpeg?.available === true
      const env = await checkBackendEnvironment()
      setFfmpeg({ available: env.ffmpeg_available, path: env.ffmpeg_path })
      if (env.ffmpeg_available && restartIfReady && !prevAvailable) {
        // 后端只在启动时读 FFMPEG_BIN_PATH，新放进来的 FFmpeg 需要重启 sidecar 才生效
        await restartBackendSidecar()
        setFfmpegNotice('已找到 FFmpeg，后端已重启并启用它。')
      } else if (env.ffmpeg_available) {
        setFfmpegNotice('已找到 FFmpeg。')
      } else if (restartIfReady) {
        setFfmpegNotice('还是没找到 ffmpeg.exe。确认文件放在安装目录的 ffmpeg 文件夹里（文件名必须是 ffmpeg.exe）后再试。')
      }
      return env.ffmpeg_available
    }
    catch (e: any) {
      setFfmpegNotice(`检测失败：${errText(e)}`)
      return false
    }
    finally {
      setCheckingFfmpeg(false)
    }
  }, [ffmpeg])

  useEffect(() => {
    if (!isDesktop) return
    refreshFfmpeg(false)
    // 只在挂载时自动检查一次，后续由「重新检测」按钮触发
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  async function saveProvider() {
    setError('')
    if (!apiKey.trim()) { setError('请填 API Key（没有的话可以先点「稍后设置」）'); return }
    if (!baseUrl.trim()) { setError('请填 API 地址'); return }
    if (!providerName.trim()) { setError('请填供应商名'); return }
    if (!modelName.trim()) { setError('请填模型名'); return }
    setSavingProvider(true)
    try {
      const name = providerName.trim()
      let pid: string | undefined

      // 后端 seed_default_providers() 会预置 OpenAI / DeepSeek / Qwen 等同名供应商，
      // 直接 add_provider 撞名会报「供应商名称已存在」。所以：撞名时改为
      // 「找到那个已存在的同名供应商 → 更新它的 key / base_url」而不是新建。
      // 这些调用都带 silent:true —— 撞名是预期内的，不弹全局红 toast。
      try {
        const res: any = await addProvider({
          name,
          api_key: apiKey.trim(),
          base_url: baseUrl.trim(),
          type: 'custom',
          logo: 'custom',
        }, { silent: true })
        pid = (res?.data ?? res) as string | undefined
        if (!pid) throw new Error('后端未返回 provider id')
      }
      catch (addErr: any) {
        const msg = errText(addErr)
        if (!msg.includes('已存在')) throw addErr
        // 撞名：复用已存在的同名供应商
        const list = ((await getProviderList({ silent: true })) || []) as unknown as Array<{ id?: string, name?: string }>
        const existing = list.find(p => p?.name === name)
        if (!existing?.id) throw new Error(`供应商「${name}」已存在但无法定位，请换个名字`)
        pid = existing.id
        await updateProviderById({
          id: pid,
          api_key: apiKey.trim(),
          base_url: baseUrl.trim(),
          enabled: 1,
        }, { silent: true })
      }

      // 加一个默认 model（同名 model 已存在时后端会报错，这里也容错）
      try {
        await addModel({ provider_id: pid!, model_name: modelName.trim() }, { silent: true })
      }
      catch (modelErr: any) {
        const msg = errText(modelErr)
        if (!msg.includes('已存在')) throw modelErr
        // 模型已存在，直接继续
      }

      // 测试连通（失败不阻断流程，让用户自己决定继续）
      try { await testConnection({ id: pid!, model: modelName.trim() }, { silent: true }) }
      catch (e: any) {
        console.warn('测试连接失败：', errText(e))
      }
      next()
    }
    catch (e: any) {
      setError(`保存失败：${errText(e)}`)
    }
    finally {
      setSavingProvider(false)
    }
  }

  async function saveTranscriber() {
    setError('')
    setSavingTranscriber(true)
    try {
      // fast-whisper / mlx-whisper 需指定 model size；在线 (groq/bcut/kuaishou) 不用
      const needsSize = transcriberType === 'fast-whisper' || transcriberType === 'mlx-whisper'
      await updateTranscriberConfig({
        transcriber_type: transcriberType,
        ...(needsSize ? { whisper_model_size: DEFAULT_LOCAL_MODEL_SIZE } : {}),
      } as any)
      if (needsSize) {
        // 首次引导下载：默认档位 medium 约 1.5 GB。下载在后台跑，失败不阻断引导 ——
        // 后端 is_model_ready 会拦住未下载的档位，用户回到「音频转写配置」能看到进度与重试。
        setFfmpegNotice(`已开始下载 ${DEFAULT_LOCAL_MODEL_SIZE} 转写模型（约 1.5 GB），可继续下一步；进度在「设置 → 音频转写配置」查看。`)
        downloadModel({
          model_size: DEFAULT_LOCAL_MODEL_SIZE,
          transcriber_type: transcriberType,
        }).catch((e: unknown) => {
          console.warn('引导页触发模型下载失败：', errText(e))
        })
      }
      next()
    }
    catch (e: any) {
      setError(`保存失败：${errText(e)}`)
    }
    finally {
      setSavingTranscriber(false)
    }
  }

  function finish() {
    markOnboarded()
    // 引导结束后落到工作台首页（桌面端用 HashRouter，/inbox 就是 #/inbox）
    navigate('/inbox', { replace: true })
  }

  // 回车 = 保存并下一步；Tab 交给浏览器原生顺序（四个输入框都能正常 Tab）
  function onProviderKeyDown(e: ReactKeyboardEvent<HTMLInputElement>) {
    if (e.key !== 'Enter') return
    e.preventDefault()
    if (!savingProvider) saveProvider()
  }

  return (
    // 窗口不最大化时（1024×700）第 2 步内容会超过一屏，这里必须是可滚动容器；
    // 用 m-auto 而不是 items-center 居中，内容超高时才不会被裁掉顶部。
    <div className="h-full w-full overflow-y-auto bg-gradient-to-br from-blue-50 to-pink-50 p-6 dark:from-slate-900 dark:to-slate-950">
      <div className="flex min-h-full justify-center">
        <div className="bg-background m-auto w-full max-w-xl rounded-xl border border-border p-6 shadow-lg">
        <div className="flex items-center gap-3 mb-4">
          <img src={logo} alt="logo" className="h-10 w-10" />
          <div>
            <h1 className="text-xl font-bold">欢迎使用 书童 Pageboy</h1>
            <p className="text-xs text-muted-foreground">三步配置后就可以开始把视频转笔记，每一步都可以稍后再弄。</p>
          </div>
        </div>

        {/* Stepper */}
        <div className="mb-5 flex items-center gap-2 text-xs text-muted-foreground">
          {[1, 2, 3].map(s => (
            <div key={s} className="flex items-center gap-2">
              <div
                className={`flex h-6 w-6 items-center justify-center rounded-full border ${step >= s ? 'border-blue-600 bg-blue-600 text-white' : 'border-border bg-background text-muted-foreground dark:border-slate-600 dark:bg-slate-800'}`}
              >{s}</div>
              {s < 3 && <div className={`h-px w-8 ${step > s ? 'bg-blue-600' : 'bg-border dark:bg-slate-700'}`} />}
            </div>
          ))}
        </div>

        {step === 1 && (
          <section className="flex flex-col gap-3">
            <h2 className="font-semibold">第 1 步 · 模型供应商</h2>
            <p className="text-sm text-muted-foreground">填一个 OpenAI 兼容供应商：DeepSeek / Qwen / Claude / 自托管 / OpenAI 都行。</p>
            <label className="flex flex-col gap-1 text-sm">
              <span className="text-muted-foreground">供应商名（自取）</span>
              <Input
                autoFocus
                value={providerName}
                onChange={e => setProviderName(e.target.value)}
                onKeyDown={onProviderKeyDown}
              />
            </label>
            <label className="flex flex-col gap-1 text-sm">
              <span className="text-muted-foreground">API 地址</span>
              <Input
                value={baseUrl}
                onChange={e => setBaseUrl(e.target.value)}
                onKeyDown={onProviderKeyDown}
              />
            </label>
            <label className="flex flex-col gap-1 text-sm">
              <span className="text-muted-foreground">API Key</span>
              <Input
                type="password"
                value={apiKey}
                onChange={e => setApiKey(e.target.value)}
                onKeyDown={onProviderKeyDown}
              />
            </label>
            <label className="flex flex-col gap-1 text-sm">
              <span className="text-muted-foreground">模型名（如 gpt-4o-mini / deepseek-chat / qwen-turbo）</span>
              <Input
                value={modelName}
                onChange={e => setModelName(e.target.value)}
                onKeyDown={onProviderKeyDown}
              />
            </label>
            {error && <div className="text-xs text-red-600">{error}</div>}
            <div className="flex gap-2 justify-between items-center">
              <button className="text-sm text-muted-foreground hover:text-foreground" onClick={next}>
                稍后设置
              </button>
              <button className="px-4 py-1.5 text-sm rounded bg-blue-600 text-white hover:bg-blue-700 disabled:opacity-50" disabled={savingProvider} onClick={saveProvider}>
                {savingProvider ? '保存中…' : '保存并下一步'}
              </button>
            </div>
            <p className="text-xs text-muted-foreground">以后也能在「设置 → 模型供应商」里随时补填或修改。</p>
          </section>
        )}

        {step === 2 && (
          <section className="flex flex-col gap-3">
            <h2 className="font-semibold">第 2 步 · 音频转写引擎</h2>
            <p className="text-sm text-muted-foreground">把视频音频转成文字。<strong>推荐在线引擎</strong>，免下载本地模型。</p>
            <div className="grid gap-2">
              {[
                { value: 'groq', title: 'Groq（在线，推荐）', desc: '注册 https://groq.com/ 拿免费 key；速度快、英文语料佳。无需本地模型。' },
                { value: 'bcut', title: '必剪（在线，免登）', desc: '免登，中文表现好；偶尔限流。' },
                { value: 'kuaishou', title: '快手（在线，免登）', desc: '与必剪类似，备选。' },
                { value: 'fast-whisper', title: 'Faster Whisper（本地）', desc: '完全离线；默认档位 medium 首次需下载约 1.5 GB（可在「设置 → 音频转写配置」换更小的 base / small）。CPU 慢。' },
              ].map(opt => (
                <label key={opt.value} className={`flex gap-3 p-3 rounded border cursor-pointer ${transcriberType === opt.value ? 'border-blue-600 bg-blue-50 dark:bg-blue-950/40' : 'border-border hover:border-blue-400'}`}>
                  <input type="radio" name="transcriber" value={opt.value} checked={transcriberType === opt.value} onChange={e => setTranscriberType(e.target.value)} />
                  <div>
                    <div className="text-sm font-medium">{opt.title}</div>
                    <div className="text-xs text-muted-foreground mt-0.5">{opt.desc}</div>
                  </div>
                </label>
              ))}
            </div>

            {/* FFmpeg 环境检查：下载 / 抽音频 / 截图都依赖它，缺失时给中文提示与获取入口 */}
            {isDesktop && (
              <div className={`rounded border p-3 text-sm ${ffmpeg?.available ? 'border-green-300 bg-green-50 dark:bg-green-950/30' : 'border-amber-300 bg-amber-50 dark:bg-amber-950/30'}`}>
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-medium">FFmpeg：</span>
                  <span>{checkingFfmpeg ? '检测中…' : ffmpeg === null ? '未检测' : ffmpeg.available ? '已就绪' : '未检测到'}</span>
                  {ffmpeg?.path && <span className="text-xs text-muted-foreground break-all">{ffmpeg.path}</span>}
                </div>
                {!checkingFfmpeg && ffmpeg?.available === false && (
                  <div className="mt-2 flex flex-col gap-2">
                    <p className="text-xs leading-relaxed">
                      下载视频、抽取音频、截取画面都需要 FFmpeg。请点击下面的按钮下载官方压缩包，
                      解压后把其中的 <code>ffmpeg.exe</code> 放到「安装目录\ffmpeg\」文件夹里
                      （安装目录就是 Pageboy 主程序所在的文件夹），然后点「我已放好，重新检测」。
                    </p>
                    <div className="flex flex-wrap gap-2">
                      <button
                        className="px-3 py-1.5 text-xs rounded bg-blue-600 text-white hover:bg-blue-700"
                        onClick={() => openExternalUrl(FFMPEG_DOWNLOAD_PAGE).catch(e => setFfmpegNotice(`打开浏览器失败：${errText(e)}`))}
                      >
                        打开 FFmpeg 下载页
                      </button>
                      <button
                        className="px-3 py-1.5 text-xs rounded border border-border hover:bg-accent"
                        onClick={() => openInstallDirectory().catch(e => setFfmpegNotice(`打开安装目录失败：${errText(e)}`))}
                      >
                        打开安装目录
                      </button>
                      <button
                        className="px-3 py-1.5 text-xs rounded border border-border hover:bg-accent disabled:opacity-50"
                        disabled={checkingFfmpeg}
                        onClick={() => refreshFfmpeg(true)}
                      >
                        我已放好，重新检测
                      </button>
                    </div>
                  </div>
                )}
                {ffmpegNotice && <div className="mt-2 text-xs text-muted-foreground">{ffmpegNotice}</div>}
              </div>
            )}

            {error && <div className="text-xs text-red-600">{error}</div>}
            <div className="flex gap-2 justify-between items-center">
              <button className="text-sm text-muted-foreground hover:text-foreground" onClick={prev}>上一步</button>
              <div className="flex items-center gap-3">
                <button className="text-sm text-muted-foreground hover:text-foreground" onClick={next}>先跳过</button>
                <button className="px-4 py-1.5 text-sm rounded bg-blue-600 text-white hover:bg-blue-700 disabled:opacity-50" disabled={savingTranscriber} onClick={saveTranscriber}>
                  {savingTranscriber ? '保存中…' : '保存并下一步'}
                </button>
              </div>
            </div>
            <p className="text-xs text-muted-foreground">跳过后会使用默认引擎（必剪），可在「设置 → 转写引擎」里改。</p>
          </section>
        )}

        {step === 3 && (
          <section className="flex flex-col gap-3">
            <h2 className="font-semibold">第 3 步 · Cookie 同步（可选）</h2>
            <p className="text-sm text-muted-foreground">
              想总结 <strong>B 站 / 抖音 / 快手</strong> 等需要登录态的平台时，需要把浏览器 cookie 复制到「下载配置」页。
              <br />
              YouTube 一般不需要 cookie。先跳过也没问题，到时再去配。
            </p>
            <div className="rounded bg-muted p-3 text-xs text-muted-foreground">
              提示：插件版（<a className="text-blue-600 underline" href="https://github.com/leileistart/BiliNote-Optimized/tree/master/BillNote_extension" target="_blank" rel="noreferrer">浏览器插件</a>）支持一键 cookie 同步；桌面版需手动复制。
            </div>
            <div className="flex gap-2 justify-between items-center">
              <button className="text-sm text-muted-foreground hover:text-foreground" onClick={prev}>上一步</button>
              <div className="flex items-center gap-3">
                <button className="text-sm text-muted-foreground hover:text-foreground" onClick={finish}>
                  跳过，进入工作台
                </button>
                <button className="px-4 py-1.5 text-sm rounded bg-blue-600 text-white hover:bg-blue-700" onClick={finish}>
                  完成，进入工作台
                </button>
              </div>
            </div>
          </section>
        )}
        </div>
      </div>
    </div>
  )
}

export default Onboarding
