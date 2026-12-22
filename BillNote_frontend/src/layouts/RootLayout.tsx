import type { ReactNode, FC } from 'react'
// import "@/global.css"
import { Toaster } from 'react-hot-toast'

interface RootLayoutProps {
  children: ReactNode
}

export const metadata = {
  title: '书童 Pageboy - 视频笔记生成器',
  description: '通过视频链接结合大模型自动生成对应的笔记',
}

const RootLayout: FC<RootLayoutProps> = ({ children }) => {
  return (
    // 这里只负责「整屏容器 + 主题色」，不要写死 bg-neutral-100 / text-neutral-900：
    // 写死浅色会让暗色模式下所有没有显式 text-* 的文本（标题、输入框内容）变成黑底黑字，
    // 用户表现为「输入框有焦点但打字没反应」。min-h-screen 也会让子元素的 h-full 塌成
    // auto，页面只占内容高度，下方露出整块白底。
    <div className="bg-background text-foreground h-full w-full overflow-hidden font-sans">
      <Toaster
        position="top-center" // 顶部居中显示
        toastOptions={{
          style: {
            borderRadius: '8px',
            background: '#333',
            color: '#fff',
          },
        }}
      />
      {children}
    </div>
  )
}

export default RootLayout
