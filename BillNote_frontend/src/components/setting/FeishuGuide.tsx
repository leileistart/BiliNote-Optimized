import { FC, useState } from 'react'
import toast from 'react-hot-toast'
import { openExternalUrl } from '@/services/desktop'

/**
 * 飞书接入教程（设置 → 推送与集成 页内）。
 *
 * 设计目标：没碰过飞书开放平台的人，照着能一步步走完。
 * 两条路：
 *   A 群消息  —— 30 秒、1 个输入框、不用去开放平台（新手推荐）
 *   B 云文档  —— 约 5 分钟、一次配好长期用、产出一篇 docx 文档
 * 每步都写清「点哪里 / 会看到什么 / 注意什么」，底部附常见卡点对照表。
 */

const openDevConsole = () => {
  openExternalUrl('https://open.feishu.cn/app').catch(() => window.open('https://open.feishu.cn/app', '_blank'))
}

const copyText = async (text: string, label: string) => {
  try {
    await navigator.clipboard.writeText(text)
    toast.success(`已复制 ${label}`)
  } catch {
    toast.error('复制失败，请手动选中复制')
  }
}

type PathKey = 'bot' | 'doc'

interface StepProps {
  n: number
  title: string
  children: React.ReactNode
}

const Step: FC<StepProps> = ({ n, title, children }) => (
  <li className="pb-gstep">
    <div className="pb-gstep-h">
      <span className="pb-gstep-n">{n}</span>
      <b>{title}</b>
    </div>
    <div className="pb-gstep-b">{children}</div>
  </li>
)

const FeishuGuide: FC = () => {
  const [path, setPath] = useState<PathKey>('bot')

  return (
    <div className="pb-fguide">
      <div className="pb-fguide-head">
        <div>
          <h3>飞书怎么接？两条路，任选一条</h3>
          <p className="pb-caption">
            第一次用推荐先走 <b>A 群消息</b>（30 秒、只填 1 个框）；想要「每次推送生成一篇飞书文档」再走 <b>B 云文档</b>（约 5 分钟，配一次长期用）。
          </p>
        </div>
        <div className="pb-fguide-tabs" role="tablist">
          <button
            type="button"
            role="tab"
            aria-selected={path === 'bot'}
            className={`pb-fguide-tab${path === 'bot' ? ' on' : ''}`}
            onClick={() => setPath('bot')}
          >
            A 飞书群消息 <span className="pb-gtag">30 秒 · 最简</span>
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={path === 'doc'}
            className={`pb-fguide-tab${path === 'doc' ? ' on' : ''}`}
            onClick={() => setPath('doc')}
          >
            B 飞书云文档 <span className="pb-gtag">约 5 分钟</span>
          </button>
        </div>
      </div>

      {path === 'bot' ? (
        <div className="pb-fguide-body">
          <p className="pb-glead">
            适合：就想把读完的笔记一键发到自己手机上看看。全过程在飞书里完成，<b>不用碰开放平台</b>。
          </p>
          <ol className="pb-gsteps">
            <Step n={1} title="在飞书里建一个「只有自己」的群（当私人收件箱）">
              <p>
                <b>电脑端</b>：打开飞书 → 主界面右上角「＋」→「发起群聊」→ 搜索框里输入自己的名字并勾选 → 点「确定」。
              </p>
              <p>
                <b>手机端</b>：消息页右上角「＋」→「发起群聊」→ 勾选自己 →「完成」。
              </p>
              <p className="pb-gnote">如果提示至少需要两个人，就随便再加一位好友/同事，不影响最后的效果。</p>
            </Step>
            <Step n={2} title="往群里加一个「自定义机器人」">
              <p>点进刚才的群 → 右上角「···」（群设置）→「群机器人」→「添加机器人」→ 选「自定义机器人」。</p>
              <p>机器人名字填「书童」（方便认），点「添加」。</p>
            </Step>
            <Step n={3} title="复制 Webhook 地址，顺手看一下安全设置">
              <p>
                添加成功后页面会给出一个地址，形如 <code>https://open.feishu.cn/open-apis/bot/v2/hook/xxxxxxxx</code>，点旁边「复制」。
              </p>
              <p>
                <b>安全设置</b>：选「自定义关键词」并填 <code>书童</code>（书童发的消息标题开头就是「【书童】」，所以一定能匹配）。
                <b>不要</b>勾「签名校验」和「IP 白名单」——书童不支持这两种校验，开了会发不出去。
              </p>
            </Step>
            <Step n={4} title="回书童，把地址填进来">
              <p>
                设置 → 推送与集成 → 点「＋ 新增飞书群消息」→ 名称随便写（如「我的飞书群」）→ 把地址粘进
                「群机器人 Webhook 地址」→「保存」。
              </p>
            </Step>
            <Step n={5} title="点「测试」验一眼">
              <p>在目标卡片上点「测试」→ 群里收到一条「书童推送测试」消息，就通了。</p>
              <p className="pb-gnote">没收到？到下面「卡住了？对照这张表」里查。</p>
            </Step>
            <Step n={6} title="以后怎么用">
              <p>
                打开任意一篇笔记 → 阅读页点「推送」→ 选这个目标。群里会收到一条消息：<b>标题 + 最多 3 条要点 + 原文链接</b>。
                注意：这条路发的是<b>消息</b>，不会生成飞书文档。
              </p>
            </Step>
          </ol>
        </div>
      ) : (
        <div className="pb-fguide-body">
          <p className="pb-glead">
            适合：希望每次推送都在飞书云空间生成一篇完整的云文档。需要到飞书开放平台建一个「自建应用」，<b>只做一次</b>，后面一直用。
          </p>
          <ol className="pb-gsteps">
            <Step n={1} title="建一个「企业自建应用」">
              <p>
                <button type="button" className="pb-btn pb-btn-outline pb-btn-sm" onClick={openDevConsole}>
                  打开飞书开放平台 · 开发者后台
                </button>{' '}
                用飞书账号登录 → 首页点「创建企业自建应用」→ 应用名称填「书童」→ 说明、图标可以跳过 →「创建」。
              </p>
            </Step>
            <Step n={2} title="给应用开通两个权限（关键）">
              <p>
                左侧「开发配置」→「权限管理」→ 点「开通权限」→ 身份类型选<b>应用身份权限</b>（不是「用户身份权限」）→ 在搜索框里
                逐个搜索下面两个，勾选后点「确认开通权限」（或页面上方的「批量开通」）：
              </p>
              <ul className="pb-gchecks">
                <li>
                  <code>docx:document</code> —— 中文名「创建及编辑新版文档」。负责<b>建文档、写正文</b>。
                  <button type="button" className="pb-btn pb-btn-quiet pb-btn-sm" onClick={() => copyText('docx:document', 'docx:document')}>
                    复制
                  </button>
                </li>
                <li>
                  <code>drive:drive</code> —— 中文名「查看、评论、编辑和管理云空间中所有文件」。负责<b>列文件夹、确认文档有没有进文件夹</b>。
                  <button type="button" className="pb-btn pb-btn-quiet pb-btn-sm" onClick={() => copyText('drive:drive', 'drive:drive')}>
                    复制
                  </button>
                </li>
              </ul>
              <p className="pb-gnote">
                两个都要开。少开 <code>drive:drive</code> 的话，文档虽然能建出来，但会落在应用自己的空间里，<b>进不了你指定的文件夹</b>。
              </p>
            </Step>
            <Step n={3} title="发布版本（不发布不生效！）">
              <p>
                左侧「应用发布」→「版本管理与发布」→「创建版本」→ 版本号随便填（如 <code>1.0.0</code>）→「可用范围」至少包含你自己 →
                页面底部「保存」→ 弹窗里点「申请线上发布」。
              </p>
              <p>
                之后等待管理员审核：如果自己就是管理员，通常立即通过；如果是公司账号，可能需要公司管理员点一下通过（也可以找管理员催一下）。
              </p>
              <p className="pb-gnote">
                ⚠️ 以后每次<b>改过权限</b>，都要回到这一步重新发一个新版本，新权限才会生效。
              </p>
            </Step>
            <Step n={4} title="复制 App ID 和 App Secret">
              <p>
                左侧「凭证与基础信息」→ 页面上有 <b>App ID</b>（<code>cli_</code> 开头）和 <b>App Secret</b>（点「显示」后能看到）→
                把两个都「复制」出来。不用分清哪个是哪个：一起复制粘贴，书童会自动认出来。
              </p>
            </Step>
            <Step n={5} title="回书童新建目标，整段粘贴">
              <p>
                设置 → 推送与集成 → 点「＋ 新增飞书云文档」→ 名称写「我的飞书」→ 把刚才复制的 App ID + App Secret 一起粘进
                「快捷粘贴」框 → 看到「已识别：App ID、App Secret」就对了。
              </p>
            </Step>
            <Step n={6} title="（建议做）指定一个目标文件夹">
              <p>不指定也能用（文档会建在应用根目录，在飞书里不太好找）。指定后文档会规规矩矩落在你的文件夹里：</p>
              <ul className="pb-gchecks">
                <li>
                  <b>a.</b> 飞书 → 云空间 →「新建」→ 文件夹 → 起名「书童」。
                </li>
                <li>
                  <b>b.</b> 点进这个文件夹，把浏览器<b>地址栏里的整条链接</b>复制下来（形如 <code>https://xxx.feishu.cn/drive/folder/xxxxxxxxxx?from=...</code>）。
                </li>
                <li>
                  <b>c.</b> 在这个文件夹里点右上角「···」（或「分享」）→「添加协作者」→ 搜索框输入你的应用名「书童」→ 选中它 →
                  权限选<b>「可编辑」</b> → 确定。<span className="pb-gnote">这一步别漏：不给应用文件夹权限，文档进不来。</span>
                </li>
                <li>
                  <b>d.</b> 把 b 里的整条链接粘到书童表单的「云空间文件夹」框里，<b>整条粘</b>就行（书童会自动截取 token）。
                </li>
              </ul>
            </Step>
            <Step n={7} title="保存 → 点「测试」">
              <p>点「保存」→ 在目标卡片上点「测试」→ 飞书里出现《书童推送测试》文档，就成功了。</p>
              <p className="pb-gnote">
                如果提示「文档已创建，但没有出现在指定文件夹里」→ 多半是 <code>drive:drive</code> 没开或开了没重新发布版本，见下方对照表。
              </p>
            </Step>
            <Step n={8} title="以后怎么用">
              <p>
                打开任意一篇笔记 → 阅读页点「推送」→ 选这个目标 → 飞书云空间里多一篇文档。文档的所有者会显示为机器人（应用身份），这是正常的。
              </p>
            </Step>
          </ol>
        </div>
      )}

      <details className="pb-gfaq">
        <summary>卡住了？对照这张表自己解决</summary>
        <div className="pb-gfaq-grid">
          <div className="pb-gfaq-h">你看到的提示 / 现象</div>
          <div className="pb-gfaq-h">原因和怎么办</div>

          <div>保存时提示「请填写：App Secret」</div>
          <div>「快捷粘贴」没识别到：回 B 第 4 步，点「显示」后再复制一次 App Secret。</div>

          <div>测试报「应用没有该文件夹权限」</div>
          <div>文件夹还没把应用加为协作者：回 B 第 6 步 c，把「书童」应用添加为「可编辑」协作者。</div>

          <div>提示「文档已创建，但没有出现在指定文件夹里」</div>
          <div>
            两种情况：① <code>drive:drive</code> 没开通（B 第 2 步）；② 开通了但没重新发布版本（B 第 3 步）。改完权限一定要再发一次版本。
          </div>

          <div>测试报「凭据无效 / invalid」或 401</div>
          <div>App ID 或 App Secret 抄错了（多了空格、少了一两位）：回 B 第 4 步重新复制粘贴。</div>

          <div>点「申请线上发布」后一直是「审核中」</div>
          <div>公司账号需要企业管理员审核：找管理员在飞书「管理后台」里通过。自己就是管理员的话通常立即通过。</div>

          <div>群里收不到消息（后台报关键词 / 签名错误）</div>
          <div>
            回群设置 →「群机器人」→ 点你的机器人 →「安全设置」：勾了「自定义关键词」的话，关键词必须含 <b>书童</b>；
            「签名校验」「IP 白名单」都关掉。
          </div>

          <div>手机上找不到「群机器人」入口</div>
          <div>换电脑端飞书操作：进入群 → 右上角「···」→「群机器人」→「添加机器人」。</div>
        </div>
      </details>
    </div>
  )
}

export default FeishuGuide
