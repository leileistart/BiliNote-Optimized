import { NavLink, useLocation } from 'react-router-dom'

/**
 * 设置左栏：按「这项设置影响什么」分组，不按后端模块平铺。
 * 分组依据见 docs/pageboy-ui-handoff.md 3.4。
 *
 * 「音频转写配置」「下载配置」「部署监控」三个工程语境名称不改：
 * 错误文案已经引用这些全名，改动收益不抵成本。
 */

interface MenuGroup {
  title: string
  items: { label: string; to: string }[]
}

const GROUPS: MenuGroup[] = [
  {
    title: '模型',
    items: [{ label: '模型供应商', to: '/settings/model' }],
  },
  {
    title: '转写与下载',
    items: [
      { label: '音频转写配置', to: '/settings/transcriber' },
      { label: '下载配置', to: '/settings/download' },
      { label: '手机投递', to: '/settings/mobile-capture' },
    ],
  },
  {
    title: '应用',
    items: [
      { label: '生成预设', to: '/settings/presets' },
      { label: '推送与集成', to: '/settings/push' },
      { label: '知识库', to: '/settings/knowledge' },
      { label: 'Agent / MCP 接入', to: '/settings/agent' },
      { label: '桌面端', to: '/settings/desktop' },
      { label: '部署监控', to: '/settings/monitor' },
    ],
  },
  {
    title: '关于',
    items: [{ label: '关于', to: '/settings/about' }],
  },
]

const Menu = () => {
  const { pathname } = useLocation()
  const isCurrent = (to: string) => pathname === to || pathname.startsWith(`${to}/`)

  return (
    <nav className="pb-set-menu" aria-label="设置分类">
      {GROUPS.map(group => (
        <div key={group.title} className="pb-set-group">
          <div className="pb-set-group-title">{group.title}</div>
          {group.items.map(item => (
            <NavLink
              key={item.to}
              to={item.to}
              className="pb-set-item"
              aria-current={isCurrent(item.to) ? 'page' : undefined}
            >
              {item.label}
            </NavLink>
          ))}
        </div>
      ))}
    </nav>
  )
}

export default Menu
