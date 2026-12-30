import { useState } from 'react'
import toast from 'react-hot-toast'
import { Check, Copy, Loader2, PlugZap, ShieldAlert } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { ScrollArea } from '@/components/ui/scroll-area'
import { getSysHealth } from '@/services/system'

/**
 * Agent / MCP 接入说明页。
 *
 * 后端接口与 stdio MCP 服务已完整实现（backend/integrations/mcp_server.py），
 * 本页负责把配置片段、前置条件与连通性自检交到用户手里，不直接拉起 stdio 子进程。
 */

const MCP_CONFIG = `{
  "mcpServers": {
    "pageboy": {
      "command": "python",
      "args": ["<书童仓库绝对路径>/backend/integrations/mcp_server.py"],
      "env": {
        "PAGEBOY_SERVER": "http://127.0.0.1:8483"
      }
    }
  }
}`

const TOOLS = [
  { name: 'submit_video', desc: '提交视频链接，立刻返回 task_id', args: 'url, platform?' },
  { name: 'get_task_status', desc: '查询任务进度与阶段', args: 'task_id' },
  { name: 'get_note', desc: '取回 Markdown 笔记与书面原文', args: 'task_id' },
  { name: 'list_tasks', desc: '列出最近任务', args: 'limit?' },
  { name: 'cancel_task', desc: '取消排队中的任务', args: 'task_id' },
]

const AgentPage = () => {
  const [copied, setCopied] = useState(false)
  const [checking, setChecking] = useState(false)
  const [checkResult, setCheckResult] = useState<{ ok: boolean; detail: string } | null>(null)

  const copyConfig = async () => {
    try {
      await navigator.clipboard.writeText(MCP_CONFIG)
      setCopied(true)
      toast.success('配置片段已复制，把 <书童仓库绝对路径> 替换成实际路径即可')
      window.setTimeout(() => setCopied(false), 2000)
    } catch {
      toast.error('复制失败，请手动选中复制')
    }
  }

  const checkBackend = async () => {
    setChecking(true)
    try {
      const health = await getSysHealth()
      const ok = health.backend === 'ok'
      setCheckResult({
        ok,
        detail: ok
          ? `后端已连接（本机 127.0.0.1:8483；数据库${health.db === 'ok' ? '正常' : '异常'}）`
          : '后端返回的 health 状态异常，请确认书童后端已启动',
      })
    } catch (e) {
      setCheckResult({
        ok: false,
        detail: `连不上后端：${(e as Error)?.message || '请确认书童已启动且端口为 8483'}`,
      })
    } finally {
      setChecking(false)
    }
  }

  return (
    <ScrollArea className="h-full overflow-y-auto bg-background">
      <div className="container">
        <h1>Agent / MCP 接入</h1>
        <p className="pb-ui">
          让 Claude / WorkBuddy 等 AI 助手直接把视频链接交给书童生成笔记，不用再切回窗口手动粘贴。
        </p>

        <Card>
          <CardHeader>
            <CardTitle>它怎么工作</CardTitle>
            <CardDescription>一次注册，以后对话里直接说「把这条链接做成笔记」</CardDescription>
          </CardHeader>
          <CardContent className="pb-ui">
            <p>
              MCP 是 AI 助手调用外部工具的标准协议。书童后端自带一个 Python stdio 服务
              <code> backend/integrations/mcp_server.py</code>：不需要你手动启动、也不占端口，
              Agent 需要时自动把它作为子进程拉起来，通过标准输入输出交换消息，用完即关。
            </p>
            <p className="mt-2">
              典型调用链：<code>submit_video</code> 立刻拿到 task_id → 每隔约 3 秒轮询
              <code> get_task_status</code> → 完成后用 <code>get_note</code> 取回 Markdown 笔记。
            </p>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>前置条件</CardTitle>
            <CardDescription>先确认这三项，再写配置</CardDescription>
          </CardHeader>
          <CardContent className="pb-ui">
            <ol className="list-decimal space-y-1 pl-5">
              <li>书童后端已启动，默认地址 <code>http://127.0.0.1:8483</code>。</li>
              <li>本机有 Python 3.10+，并安装过 <code>pip install -r backend/requirements-agent.txt</code>。</li>
              <li>你用的是源码仓库部署：<strong>当前 Windows 安装包未内置 MCP 脚本</strong>，安装包用户请先用源码方式运行该脚本。</li>
            </ol>
            <div className="mt-3 flex flex-wrap items-center gap-3">
              <Button size="sm" variant="outline" onClick={checkBackend} disabled={checking}>
                {checking ? <Loader2 className="mr-1 h-4 w-4 animate-spin" /> : <PlugZap className="mr-1 h-4 w-4" />}
                连通性自检
              </Button>
              {checkResult && (
                <span className={checkResult.ok ? 'text-green-600 text-sm' : 'text-red-600 text-sm'}>
                  {checkResult.detail}
                </span>
              )}
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>客户端配置片段</CardTitle>
            <CardDescription>粘贴进 Agent 客户端的 mcp.json / claude_desktop_config.json，重启客户端生效</CardDescription>
          </CardHeader>
          <CardContent>
            <pre className="bg-muted overflow-x-auto rounded-md p-3 font-mono text-xs leading-relaxed">
              {MCP_CONFIG}
            </pre>
            <div className="mt-3 flex flex-wrap items-center gap-2">
              <Button size="sm" onClick={copyConfig}>
                {copied ? <Check className="mr-1 h-4 w-4" /> : <Copy className="mr-1 h-4 w-4" />}
                {copied ? '已复制' : '一键复制'}
              </Button>
              <span className="text-muted-foreground text-xs">
                把 <code>&lt;书童仓库绝对路径&gt;</code> 替换成你本机的真实路径；Windows 示例：
                <code>D:\code\BiliNote-Optimized\backend\integrations\mcp_server.py</code>
              </span>
            </div>
            <p className="text-muted-foreground mt-2 text-xs">
              从别的设备访问时，在 env 里补 <code>PAGEBOY_SERVER</code> 为书童所在机器的地址，并加
              <code>PAGEBOY_TOKEN</code>（令牌在「手机投递」页获取）；旧变量名 BILINOTE_SERVER / BILINOTE_TOKEN 仍兼容。
            </p>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>可用工具（5 个）</CardTitle>
            <CardDescription>注册成功后客户端会自动发现这些工具</CardDescription>
          </CardHeader>
          <CardContent>
            <table className="w-full text-left text-sm">
              <thead>
                <tr className="border-b border-border">
                  <th className="py-1 pr-3 font-medium">工具名</th>
                  <th className="py-1 pr-3 font-medium">用途</th>
                  <th className="py-1 font-medium">关键参数</th>
                </tr>
              </thead>
              <tbody>
                {TOOLS.map(tool => (
                  <tr key={tool.name} className="border-b border-border last:border-0">
                    <td className="py-1.5 pr-3 font-mono text-xs">{tool.name}</td>
                    <td className="py-1.5 pr-3">{tool.desc}</td>
                    <td className="py-1.5 font-mono text-xs">{tool.args}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </CardContent>
        </Card>

        <div className="mt-4 rounded-md border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-xs leading-relaxed">
          <span className="inline-flex items-center gap-1 font-medium">
            <ShieldAlert className="h-4 w-4" />
            令牌安全：
          </span>
          <code>PAGEBOY_TOKEN</code> 等同于本机书童的调用凭证，不要贴进公开分享的配置或提交到 Git；
          本机回环访问无需令牌。
        </div>
      </div>
    </ScrollArea>
  )
}

export default AgentPage
