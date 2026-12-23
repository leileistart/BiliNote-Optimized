import type { ReactNode } from 'react'
import { Outlet } from 'react-router-dom'

/**
 * 设置页骨架：左栏 262px 分类 + 右栏内容。
 *
 * 品牌、导航与主题切换由应用骨架（AppShell）的顶栏提供，这里不再重复。
 * 窄屏 900 以下：左侧分类变成横向标签（见 index.css 的 .pb-set 媒体查询）。
 */
interface ISettingLayoutProps {
  Menu: ReactNode
}

const SettingLayout = ({ Menu }: ISettingLayoutProps) => {
  return (
    <div className="pb-set">
      <aside className="pb-set-side">
        <div className="pb-set-head">
          <h1 className="pb-title-l">设置</h1>
          <p className="pb-caption">配置只存在这台机器上。</p>
        </div>
        {Menu}
      </aside>
      <main className="pb-set-main">
        <Outlet />
      </main>
    </div>
  )
}

export default SettingLayout
