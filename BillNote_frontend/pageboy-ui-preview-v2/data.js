/* 书童 Pageboy · 界面确认稿 v2 · 假数据
   —— 全部为本机静态数据：无网络请求、无后端、不写入任何真实配置。
   数字在各页之间保持一致（时长 / 字数 / 段数 / 进度），便于评审时交叉核对。 */
(function (root) {
  "use strict";

  /* ---------------- 当前这一篇（生成页与阅读页共用） ---------------- */
  var EP = {
    id: "ep1",
    title: "一句字幕的十二道工序",
    show: "小宇宙 · 《长谈》第 47 期",
    guest: "苏昀",
    platform: "xiaoyuzhou",
    platformLabel: "小宇宙",
    dur: "1:29:36",
    durSec: 5376,
    chars: 5832,
    sections: 6,
    srcParas: 18,
    srcChars: 11268,
    trSegs: 214,
    trChars: 13904,
    madeAt: "12月20日 21:40",
    typeLabel: "通用笔记",
    depthLabel: "标准",
    model: "deepseek-chat",
    url: "https://www.xiaoyuzhoufm.com/episode/6a1f……"
  };

  /* 笔记正文：六节，每节带锚点，目录与一线朱都基于它 */
  var SECTIONS = [
    {
      no: "01", id: "s1", title: "一条字幕要过十二道手",
      html:
        "<p>" + EP.guest + "做字幕十二年，最多的一年过手六十部片子。她把流程拆成十二道工序：听译、断句、术语核对、时间轴、标点、双行合并、长度检查、语气词处理、译名统一、审片、回看、定稿。外行最容易忽略的是断句——一句话在屏幕上停多久，不取决于演员说得多快，取决于观众读完它的时间。</p>" +
        '<blockquote>字幕不是把话写下来，是替观众省下一次眨眼。<a class="ts" data-act="seek" data-t="724"><span class="tri">▶</span> 12:04</a></blockquote>'
    },
    {
      no: "02", id: "s2", title: "「信达雅」在片场长什么样",
      html:
        "<p>她不太用这三个字。片场里说的是三句话：意思不能错，时间轴不能飘，观众不能回头。</p>" +
        "<ul><li>意思：宁可少一个形容词，不能多一个错误的因果。</li><li>时间轴：一行不超过十四个字，单句停留不少于 1.2 秒。</li><li>观众：一句里出现两个陌生专有名词，就拆开或删一个。</li></ul>"
    },
    {
      no: "03", id: "s3", title: "机器翻译来了之后",
      html:
        "<p>2019 年之后，机翻先出稿、人再改，效率大约翻了一倍。但她认为被替代的是听写，不是判断。机器稿有三个稳定的毛病：把语气词翻成实词，把并列翻成因果，把长句拉得比原句更长。</p>" +
        '<blockquote>它不会错得离谱，它错得很均匀。均匀的错误最难查，因为你不会在某一句停下来。<a class="ts" data-act="seek" data-t="2028"><span class="tri">▶</span> 33:48</a></blockquote>'
    },
    {
      no: "04", id: "s4", title: "校对的体力",
      html:
        "<p>一天四千行。她形容校对像在跑步机上改作文：眼睛在两种语言之间来回，改到第三个小时，会开始怀疑自己的母语。团队后来定了规矩——每五十分钟离开屏幕十分钟，且不许看手机。</p>"
    },
    {
      no: "05", id: "s5", title: "观众的三秒钟",
      html:
        "<p>她做过一次对照：同一段素材，一版按语法断句，一版按呼吸断句。按呼吸断的那版，弹幕里说「看不懂」的比例少了三分之二。她说那是十二年里唯一一次觉得自己摸到了「观众」——它不是一个人，是一群人的呼吸节奏。</p>"
    },
    {
      no: "06", id: "s6", title: "如果重新开始",
      html:
        "<p>她会先学写作，再学外语：翻译的上限是母语的上限。访谈最后她说自己每天还读半小时纸质书，因为屏幕会替你断句，纸不会。</p>"
    }
  ];

  /* 原文：书面稿，18 段，与笔记逐段对应 */
  var SRC = [
    ["00:00", "我从 2012 年开始做字幕，到现在十二年。最开始是给一个纪录片小组做听译，一部五十分钟的片子，我做了十一天。"],
    ["03:12", "那时候没有机器辅助，全靠一句一句听。听不清就倒回去，一句能倒二十遍。倒到最后不是听清，是猜出来的。"],
    ["06:40", "后来我把流程拆开了，一共十二道工序：听译、断句、术语核对、时间轴、标点、双行合并、长度检查、语气词处理、译名统一、审片、回看、定稿。"],
    ["11:42", "外行最容易忽略的是断句。一句话在屏幕上停多久，不取决于演员说得多快，取决于观众读完它的时间。"],
    ["14:20", "我们的经验值是：一行最多十四个字，一句最少停一点二秒。低于这个数，观众就要回头，一回头就出戏。"],
    ["17:05", "有人问我「信达雅」怎么落到片场。我不太用这三个字，片场里说的是三句话：意思不能错，时间轴不能飘，观众不能回头。"],
    ["20:30", "意思这块，宁可少一个形容词，不能多一个错误的因果。因果是最容易被翻出来的东西，也是错得最贵的东西。"],
    ["23:15", "我举个例子。嘉宾原话是「我那时候其实是在一个非常不确定的状态里做决定的」，最后屏幕上落的是「当时我什么都没想清楚」。"],
    ["25:50", "长句要拆。一句里出现两个陌生的专有名词，就拆开，或者删掉一个。观众不需要在同一秒记住两个人名。"],
    ["27:31", "2019 年之后，机翻先出稿，我们再改，效率大概翻了一倍。但被替代的是听写，不是判断。"],
    ["30:12", "机器给的稿子有三个稳定的毛病：把语气词翻成实词，把并列翻成因果，把长句拉得比原句还长。"],
    ["33:48", "它不会错得离谱，它错得很均匀。均匀的错误最难查，因为你不会在某一句停下来。"],
    ["38:02", "校对的体力比技术重要。一天四千行，改到第三个小时，会开始怀疑自己的母语。"],
    ["41:30", "后来我们定了规矩：每五十分钟必须离开屏幕十分钟，而且不许看手机。看手机等于没休息。"],
    ["44:18", "我做了一次对照：同一段素材，一版按语法断句，一版按呼吸断句。按呼吸断的那版，弹幕里说看不懂的比例少了三分之二。"],
    ["62:30", "那是我十二年里唯一一次觉得，自己摸到了「观众」这个东西。它不是一个人，是一群人的呼吸节奏。"],
    ["78:56", "如果重新开始，我会先学写作，再学外语。翻译的上限是母语的上限，这句话我以前不信。"],
    ["86:10", "我现在每天还读半小时纸质书。因为屏幕会替你断句，纸不会。"]
  ];

  /* 转写：机器记录，未校对。前 13 段用于演示，共 214 段 */
  var TR = [
    ["00:00", 0, "呃 我从二零一二年 开始做字幕 到现在 十二年了吧"],
    ["00:14", 14, "最开始是 给一个 纪录片小组 做听译"],
    ["00:26", 26, "一部五十分钟的片子 我做了 十一天"],
    ["00:41", 41, "那时候 没有机器辅助 就是 一句一句听"],
    ["00:58", 58, "听不清 就倒回去 一句能倒 二十遍"],
    ["01:12", 72, "倒到最后 不是听清 是 猜出来的 哈哈"],
    ["01:30", 90, "后来我把流程 拆开了 一共 十二道工序"],
    ["01:47", 107, "听译 断句 术语核对 时间轴 标点"],
    ["02:03", 123, "双行合并 长度检查 语气词处理 译名统一"],
    ["02:20", 140, "然后 审片 回看 定稿"],
    ["02:38", 158, "外行 最容易忽略的 是断句"],
    ["02:52", 172, "一句话在屏幕上 停多久 不取决于 演员说得多快"],
    ["03:09", 189, "取决于 观众读完它的 时间"]
  ];

  /* 同一任务下的三个版本：重新生成会新增版本，不覆盖 */
  var VERSIONS = [
    { id: "v3", label: "第 3 版", at: "12月21日 09:12", model: "deepseek-chat", type: "通用笔记", depth: "标准", cur: true, diff: "补齐第 5 节的对照数据；第 2 节改为要点列表。" },
    { id: "v2", label: "第 2 版", at: "12月20日 22:05", model: "deepseek-chat", type: "通用笔记", depth: "精简", cur: false, diff: "按「精简」重写，全文压到 2,140 字。" },
    { id: "v1", label: "第 1 版", at: "12月20日 21:40", model: "qwen-max", type: "通用笔记", depth: "标准", cur: false, diff: "首次生成。" }
  ];

  /* ---------------- 任务：进行中 / 卡住 / 失败 / 刚完成 ---------------- */
  var STAGES = ["解析链接", "下载音视频", "转写", "整理原文", "写笔记"];

  var TASKS = [
    {
      id: "t-queue", state: "queued", stage: 0, progress: 0, elapsed: "—",
      title: "凌晨四点的面包房", platform: "哔哩哔哩", now: "排队中 · 前面还有 1 条", detail: "等待转写队列",
      log: ["10:02 已提交 · 解析链接完成"],
      stream: ""
    },
    {
      id: "t-run", state: "running", stage: 2, progress: 46, elapsed: "1 分 26 秒",
      title: "一句字幕的十二道工序", platform: "小宇宙", now: "正在转写第 98 段", detail: "18:42 / 32:14",
      log: ["12:04 解析链接完成", "12:05 下载音频 128kbps", "12:18 转写开始 · fast-whisper medium（跟随全局）", "12:20 已转写 98 / 214 段", "12:21 原文按块切分，等待转写完成"],
      stream: "一条字幕要过十二道手\n苏昀做字幕十二年，最多的一年过手六十部片子。她把流程拆成十二道工序：听译、断句、术语核对……"
    },
    {
      id: "t-stall", state: "stalled", stage: 2, progress: 52, elapsed: "4 分 12 秒",
      title: "县城咖啡馆的三年", platform: "哔哩哔哩", now: "转写没有新进展", detail: "已 2 分 05 秒无进展（阈值 60 秒）",
      log: ["09:12 解析链接完成", "09:13 下载音视频 1080P", "09:16 转写开始", "09:18 已转写 111 / 214 段"],
      stream: ""
    },
    {
      id: "t-fail", state: "failed", stage: 2, progress: 0, elapsed: "—",
      title: "剧场灯光师：把黑分成七种", platform: "抖音", now: "卡在「转写」阶段",
      log: ["08:40 解析链接完成", "08:41 下载音视频", "08:44 转写启动失败"],
      stream: ""
    },
    {
      id: "t-done", state: "done", stage: 4, progress: 100, elapsed: "用时 3 分 08 秒",
      title: "一个前端工程师的十年", platform: "YouTube", now: "笔记已生成", detail: "4,102 字 · 原文 12 段",
      log: ["07:20 解析链接完成", "07:21 下载音视频", "07:23 转写完成 186 段", "07:25 原文整理完成", "07:26 笔记已保存"],
      stream: ""
    }
  ];

  /* 失败案例：四段式（卡在哪一步 / 发生了什么 / 为什么 / 已保留了什么）+ 建议 */
  var FAILURES = {
    model: {
      key: "model",
      title: "这次没整理成。",
      stage: "转写",
      code: "WHISPER_MODEL_NOT_READY",
      what: "转写模型还没下载完",
      why: "需要 1.4 GB，当前 0.6 GB。下载完成后可以直接重试，不用重新解析链接。",
      kept: [],
      keptNote: "没有可复用的中间产物，需要从上一步重新开始。",
      hint: "继续下载会在后台完成；也可以换一个已下载好的转写模型。",
      primary: "继续下载",
      secondary: "换一个转写模型",
      secondaryGo: "set"
    },
    cookie: {
      key: "cookie",
      title: "这次没整理成。",
      stage: "下载",
      code: "XHS_COOKIE_REQUIRED",
      what: "小红书需要登录凭证",
      why: "小红书图文必须带 Cookie 才能取流，当前还没有配置，或 Cookie 已过期。",
      kept: [],
      keptNote: "没有可复用的中间产物，需要从上一步重新开始。",
      hint: "去「设置 → 下载配置 → 小红书」粘贴浏览器里的 Cookie，保存后重试。",
      primary: "去填写 Cookie",
      secondary: "从头重来",
      secondaryAct: "retry"
    },
    gpu: {
      key: "gpu",
      title: "这次没整理成。",
      stage: "转写",
      code: "GPU_CUDNN_MISSING",
      what: "缺少 cuDNN 9",
      why: "GPU 转写必需的 cuDNN 运行库没有找到，探测子进程已检查 6 个目录。",
      kept: ["已下载的音频文件", "已转写的文字（96 段）"],
      keptNote: "",
      hint: "已转写的内容可以复用：换 CPU 继续只会重跑总结，不会重新转写。",
      primary: "复用已转写内容继续",
      secondary: "从头重来",
      secondaryAct: "retry"
    }
  };

  /* ---------------- 笔记库 ---------------- */
  var LIB = [
    { id: "ep1", idx: "01", t: "一句字幕的十二道工序", dur: "1:29:36", durSec: 5376, chars: 5832, d: "12月20日", group: "本周", last: 62, unread: false, src: true, fav: true, platform: "小宇宙", type: "通用笔记", depth: "标准", tags: ["字幕", "工艺"], lead: "苏昀做字幕十二年，最多的一年过手六十部片子。" },
    { id: "ep2", idx: "02", t: "县城咖啡馆的三年", dur: "32:14", durSec: 1934, chars: 2846, d: "12月21日", group: "本周", last: 0, unread: true, src: true, fav: false, platform: "哔哩哔哩", type: "生活记录", depth: "精简", tags: ["开店", "县城"], lead: "开店第三年，他把菜单删到只剩七样。" },
    { id: "ep3", idx: "03", t: "剧场灯光师：把黑分成七种", dur: "41:07", durSec: 2467, chars: 3388, d: "12月19日", group: "本周", last: 0, unread: true, src: false, fav: false, platform: "抖音", type: "干货文章", depth: "标准", tags: ["剧场", "灯光"], lead: "黑不是没有光，是还没决定给谁光。" },
    { id: "ep4", idx: "04", t: "一个前端工程师的十年", dur: "58:20", durSec: 3500, chars: 4102, d: "12月17日", group: "本周", last: 0, unread: false, src: true, fav: true, platform: "YouTube", type: "教程指南", depth: "详细", tags: ["前端", "职业"], lead: "十年里他换过六套构建工具，只留下一套习惯。" },
    { id: "ep5", idx: "05", t: "播客剪辑师的手感", dur: "26:53", durSec: 1613, chars: 2110, d: "12月15日", group: "更早", last: 0, unread: true, src: true, fav: false, platform: "小宇宙", type: "干货文章", depth: "精简", tags: ["剪辑", "播客"], lead: "剪掉的不是废话，是让人走神的那半秒。" },
    { id: "ep6", idx: "06", t: "凌晨四点的面包房", dur: "1:12:45", durSec: 4365, chars: 5204, d: "12月12日", group: "更早", last: 0, unread: true, src: false, fav: false, platform: "哔哩哔哩", type: "生活记录", depth: "详细", tags: ["烘焙", "清晨"], lead: "第一炉出炉前，整条街只有这一扇窗亮着。" },
    { id: "ep7", idx: "07", t: "旧书店的第二次开张", dur: "47:36", durSec: 2856, chars: 3610, d: "12月09日", group: "更早", last: 0, unread: true, src: true, fav: false, platform: "小红书", type: "生活记录", depth: "标准", tags: ["书店", "城市"], lead: "书没变，只是换了一种被人看见的方式。" },
    { id: "ep8", idx: "08", t: "修表匠的手与眼", dur: "38:12", durSec: 2292, chars: 2940, d: "12月05日", group: "更早", last: 0, unread: false, src: true, fav: false, platform: "本地视频", type: "决策简报", depth: "标准", tags: ["手艺", "精密"], lead: "误差是修出来的，不是测出来的。" }
  ];

  /* 时间范围筛选用：距今天数（今天 = 12月21日，与 group「本周 / 更早」一致） */
  var DAYS_AGO = { ep1: 1, ep2: 0, ep3: 2, ep4: 4, ep5: 6, ep6: 9, ep7: 12, ep8: 16 };
  LIB.forEach(function (it) { it.daysAgo = DAYS_AGO[it.id]; });

  /* 原文状态：有原文 / 部分兜底 / 失败 / 无原文（笔记库只装完成品，原文可以缺） */
  var SRC_STATE = { ep1: "ok", ep2: "ok", ep3: "none", ep4: "ok", ep5: "partial", ep6: "failed", ep7: "ok", ep8: "none" };
  LIB.forEach(function (it) {
    it.srcState = SRC_STATE[it.id];
    it.src = it.srcState === "ok" || it.srcState === "partial";
  });

  /* ---------------- 生成页：读法选项 ---------------- */
  var PLATFORMS = ["小宇宙", "哔哩哔哩", "YouTube", "抖音", "快手", "小红书", "本地文件"];
  var MODELS = ["deepseek-chat（默认）", "qwen-max", "gpt-4o-mini", "本地 qwen2.5:14b"];
  var STYLE_TYPES = [
    { v: "general", label: "通用笔记", desc: "导语 + 30 秒看懂 + 章节详解", primary: true },
    { v: "article", label: "干货文章", desc: "观点标题 + 道法术 + 金句", primary: true },
    { v: "decision", label: "决策简报", desc: "结论 + 事实 + 行动建议", primary: true },
    { v: "tutorial", label: "教程指南", desc: "目标 + 步骤 + 坑 + 验证", primary: true },
    { v: "academic", label: "学术笔记", desc: "问题 + 方法 + 证据 + 局限", primary: false },
    { v: "minutes", label: "会议纪要", desc: "议题 + 结论 + 待办 + 分歧", primary: false },
    { v: "journal", label: "生活记录", desc: "时间线 + 片段 + 感受 + 金句", primary: false }
  ];
  var DEPTHS = [
    { v: "brief", label: "精简", range: "300~600 字", lo: 300, hi: 600, quota: 0, density: 60 },
    { v: "standard", label: "标准", range: "800~1,800 字", lo: 800, hi: 1800, quota: 6, density: 90 },
    { v: "deep", label: "详细", range: "2,000~4,000 字", lo: 2000, hi: 4000, quota: 12, density: 120 }
  ];
  var FORMATS = [
    { v: "toc", label: "目录", on: false },
    { v: "summary", label: "要点总结", on: false },
    { v: "link", label: "原片跳转", on: false },
    { v: "screenshot", label: "原片截图", on: false }
  ];

  /* 下载质量：单任务参数，不在设置页持久化 */
  var QUALITY = [
    { v: "fast", label: "快速", desc: "优先速度，画质可能降到 360P" },
    { v: "medium", label: "均衡", desc: "默认 · 720P 上下" },
    { v: "slow", label: "精细", desc: "优先画质，下载更慢" }
  ];
  /* 长视频质量档：只在 ≥25 分钟或转写 ≥12,000 字时生效；显式传值会强制走分层管线 */
  var TIERS = [
    { v: "economy", label: "省钱", desc: "章节卡更粗，调用更少" },
    { v: "standard", label: "标准", desc: "默认 · 章节卡适中" },
    { v: "fine", label: "精细", desc: "章节卡更细，更慢更贵" }
  ];
  /* 视频理解：抽帧间隔 1~30 秒，拼图网格 [行, 列] */
  var VIDEO = { interval: 6, grid: [2, 2], intervalMax: 30 };

  /* ---------------- 转写：引擎 / 档位 / 设备 / 语言 ----------------
     取值与后端校验一一对应：引擎 5 选、device 3 选、语言 5 选、档位由注册表判定。
     文本框会把这些校验风险转给用户，所以界面只给下拉。 */
  var ENGINES = [
    { v: "fast-whisper", label: "Faster Whisper（本地）", local: true,
      dep: "模型文件 + 设备；GPU 需 cuDNN 9 + cuBLAS 12，缺库自动回退 CPU 不崩",
      scene: "隐私敏感、批量、离线；长音频成本可控" },
    { v: "mlx-whisper", label: "MLX Whisper（仅 macOS）", local: true,
      dep: "仅 macOS，且需 pip install mlx_whisper", scene: "Apple 芯片机器的本地加速" },
    { v: "bcut", label: "必剪（在线）", local: false,
      dep: "无凭据；走 B 站内部接口", scene: "中文口播、想省本地算力" },
    { v: "kuaishou", label: "快手（在线）", local: false,
      dep: "无凭据；超时 300 秒", scene: "中文短音频" },
    { v: "groq", label: "Groq（在线）", local: false,
      dep: "需内置 id 为 groq 的供应商；单文件 18MB 上限，超了自动压成 64k mp3（需 ffmpeg）；走全局代理",
      scene: "要速度且不介意上传音频" }
  ];
  var DEVICES = [
    { v: "auto", label: "自动（探测到 GPU 才用）" },
    { v: "cuda", label: "GPU（CUDA）" },
    { v: "cpu", label: "CPU" }
  ];
  var LANGS = [
    { v: "auto", label: "自动识别" }, { v: "zh", label: "中文" }, { v: "en", label: "English" },
    { v: "ja", label: "日本語" }, { v: "ko", label: "한국어" }
  ];

  /* 全局转写配置（设置 → 音频转写配置）。默认档位 medium（已拍板）：精度与体积的平衡点，首次使用走引导下载。 */
  var TRANS_GLOBAL = { engine: "fast-whisper", size: "medium", device: "auto", lang: "auto" };

  /* 首次引导下载：默认档位未下载时，在生成页给一次引导，不静默降级到 tiny */
  var FIRST_GUIDE = {
    title: "第一次转写，先下载 medium 模型",
    size: "约 1.5 GB",
    eta: "宽带约 5–15 分钟，取决于网络；下载一次，之后离线可用",
    why: "medium 是精度与体积的平衡点。默认不再用 tiny 顶替——tiny 精度最低，用户多半不知道。",
    alts: [
      { k: "换 base（约 150 MB）", d: "日常够用，下载快；tiny（约 75 MB）精度最低，不建议" },
      { k: "改用在线引擎", d: "必剪 / 快手不用下载模型，但音频要上传到对方服务器" }
    ],
    later: "以后再说",
    laterNote: "收起后仍会停在「模型未下载」；到「设置 → 音频转写配置 → 模型档位」可随时下载。"
  };

  /* 内置档位：6 档默认可见 + 2 档需手动开启；turbo 必须用社区 CT2 版 */
  var WHISPER_TIERS = [
    { v: "tiny", size: "约 75 MB", state: "ready", visible: true, url: "https://huggingface.co/Systran/faster-whisper-tiny" },
    { v: "base", size: "约 150 MB", state: "ready", visible: true, url: "https://huggingface.co/Systran/faster-whisper-base" },
    { v: "small", size: "约 500 MB", state: "downloading", visible: true, url: "https://huggingface.co/Systran/faster-whisper-small" },
    { v: "medium", size: "约 1.5 GB", state: "missing", visible: true, url: "https://huggingface.co/Systran/faster-whisper-medium" },
    { v: "large-v3", size: "约 3 GB", state: "failed", visible: true, url: "https://huggingface.co/Systran/faster-whisper-large-v3",
      error: "下载中断：连接 Hugging Face 时被重置（已重试 3 次）" },
    { v: "large-v3-turbo", size: "约 1.6 GB", state: "missing", visible: true, url: "https://huggingface.co/deepdml/faster-whisper-large-v3-turbo-ct2",
      note: "必须用社区 CT2 版：Systran 没有 turbo 的 CTranslate2 转换版，用官方名会静默失败、状态一直「未下载」" },
    { v: "large-v1", size: "—", state: "missing", visible: false, url: "https://huggingface.co/Systran/faster-whisper-large-v1" },
    { v: "large-v2", size: "—", state: "missing", visible: false, url: "https://huggingface.co/Systran/faster-whisper-large-v2" }
  ];

  /* 本地模型目录：后端会扫这些位置，命名会归一化，命中就直接用，不再联网下载 */
  var LOCAL_DIR = {
    value: "D:\\模型\\whisper",
    defaultValue: "（安装目录 / 源码目录 / 工作目录 / 系统数据目录下的候选位置）",
    paths: [
      { p: "D:\\模型\\whisper", ok: true },
      { p: "D:\\模型\\whisper\\models--Systran--faster-whisper-medium", ok: false },
      { p: "C:\\Program Files\\书童\\_internal\\models", ok: false },
      { p: "C:\\Users\\Ray\\AppData\\Local\\书童\\models", ok: false },
      { p: "C:\\Users\\Ray\\.cache\\huggingface\\hub", ok: true },
      { p: "D:\\个人\\2026-个人项目\\01-编程解码\\11-Pageboy\\models", ok: false }
    ],
    found: [
      { name: "base", raw: "whisper-base", path: "D:\\模型\\whisper\\whisper-base", from: "本地目录", size: "145 MB", ok: true },
      { name: "large-v3-turbo", raw: "faster-whisper-large-v3-turbo-ct2", path: "D:\\模型\\whisper\\faster-whisper-large-v3-turbo-ct2", from: "本地目录", size: "1.6 GB", ok: true },
      { name: "small", raw: "small", path: "D:\\模型\\whisper\\small", from: "本地目录", size: "0 字节", ok: false, why: "缺 model.bin，目录不完整" }
    ]
  };

  /* 自定义模型登记：名称 + 目标（HF repo_id 或本地路径），登记后出现在档位下拉里 */
  var CUSTOM_MODELS = [
    { id: "c1", name: "large-v3-int8", target: "D:\\模型\\whisper\\large-v3-int8", kind: "本地路径" }
  ];

  /* GPU 运行库：两种真实状态，评审开关可切换 */
  /* GPU 运行库：四种检测结论（对齐后端 reason_code）+ 加速包 + 下载反馈
     ok       运行库完整            → GPU 加速
     missing  有显卡但缺运行库       → 列出缺什么、有什么影响、给自动下载与手动安装
     none     无显卡（驱动都没有）   → 走 CPU，不提示缺库、不给下载，保持原有流程
     fail     检测失败/超时          → 友好反馈 + 重新检测 + 手动排查，仍按 CPU 跑 */
  var GPU = {
    ok: {
      code: "", tone: "ok", label: "GPU 加速", device: "GPU（CUDA）", short: "GPU 加速可用",
      reason: "检测到 NVIDIA 显卡，cuDNN 9 与 cuBLAS 12 都在，转写走 GPU。",
      detail: ["显卡：NVIDIA GeForce RTX 4060", "显存：8,192 MB", "驱动：566.14", "缓存：42 秒前"],
      missing: [],
      dll: [["cudnn_ops64_9.dll", true], ["cudnn_cnn64_9.dll", true], ["cublas64_12.dll", true]],
      checked: ["C:\\Windows\\System32", "C:\\Program Files\\NVIDIA\\CUDNN\\v9\\bin",
        "书童安装目录\\_internal\\cudnn\\bin", "书童安装目录\\_internal\\cublas\\bin"]
    },
    missing: {
      code: "gpu_cudnn_missing", tone: "warn", label: "CPU（缺运行库，已回退）", device: "CPU（已回退）", short: "有显卡 · 缺运行库",
      reason: "检测到 NVIDIA 显卡，但缺少 GPU 转写必需的运行库，已自动回退 CPU。任务照常完成，只是明显更慢。",
      detail: ["显卡：NVIDIA GeForce RTX 4060", "显存：8,192 MB", "驱动：566.14", "缓存：42 秒前"],
      missing: [
        { name: "cuDNN 9", files: "cudnn_ops64_9.dll、cudnn_cnn64_9.dll",
          impact: "GPU 转写起不来；现在和之后的本地转写都走 CPU，长音频会明显变慢。" },
        { name: "cuBLAS 12", files: "cublas64_12.dll",
          impact: "矩阵运算库缺失，同样只能用 CPU。" }
      ],
      dll: [["cudnn_ops64_9.dll", false], ["cudnn_cnn64_9.dll", false], ["cublas64_12.dll", false]],
      checked: ["C:\\Windows\\System32", "C:\\Program Files\\NVIDIA\\CUDNN\\v9\\bin",
        "C:\\Program Files\\书童\\_internal\\cudnn\\bin", "C:\\Program Files\\书童\\_internal\\cublas\\bin",
        "系统 PATH 中的 2 个候选目录"]
    },
    none: {
      code: "gpu_driver_missing", tone: "muted", label: "CPU（未检测到显卡）", device: "CPU", short: "无显卡 · 走 CPU",
      reason: "没有检测到 NVIDIA 显卡，本地转写走 CPU。这是正常情况，不需要装任何运行库。",
      detail: ["显卡：未检测到 NVIDIA GPU", "缓存：42 秒前"],
      missing: [], dll: [], checked: [],
      noneNote: "如果你确实装了 NVIDIA 显卡却看到这一条，多半是驱动没装好或装完没重启；装好驱动后点「重新检测」。"
    },
    fail: {
      code: "gpu_probe_failed", tone: "warn", label: "CPU（检测未完成）", device: "CPU（按保守处理）", short: "检测未完成",
      reason: "显卡探测没有跑完（子进程超时或异常退出），已按 CPU 处理。功能不受影响，只是这次不会用 GPU。",
      detail: ["探测结论：gpu_probe_crashed", "已检查目录：0 个", "缓存：未写入"],
      missing: [], dll: [], checked: [],
      failHint: "常见原因：安全软件拦了探测子进程、驱动正在更新、或显卡被系统禁用。",
      failManual: [
        "按 Win + X → 设备管理器 → 显示适配器，看显卡是否正常、驱动有没有感叹号。",
        "刚装完驱动的话重启一次，再点「重新检测」。",
        "仍然不行就先按 CPU 转写，或改用在线转写引擎——两条路都不受影响。"
      ]
    },
    pack: {
      name: "GPU 加速包",
      size: "约 1.2 GB",
      contents: "cuDNN 9 + cuBLAS 12（含 CUDA 12 运行时）",
      autoNote: "自动下载并解压到安装目录，装完自动重新检测。",
      url: null,
      urlNote: "后端当前没有在线下载源（gpu_pack.download_url 为空）。",
      targets: ["书童安装目录\\_internal\\cudnn\\bin", "书童安装目录\\_internal\\cublas\\bin"],
      alt: "或把这两个目录加入系统 PATH（重启书童后生效）",
      manual: [
        "到 NVIDIA 官网下载 cuDNN 9 与 cuBLAS 12（需登录 NVIDIA 账号并同意授权条款）。",
        "解压后把 cuDNN 的 bin 目录内容放进 _internal\\cudnn\\bin，cuBLAS 的放进 _internal\\cublas\\bin。",
        "装完必须点「重新检测」——不点它，界面会显示 GPU 而实际仍用 CPU。"
      ],
      recheckNote: "「重新检测」会清 DLL 缓存、系统能力缓存与转录器单例。"
    }
  };

  /* 自动下载的四种反馈：进行中 / 失败 / 权限不足 / 无下载源 */
  var GPU_DL = {
    downloading: {
      title: "正在下载 GPU 加速包",
      note: "约 1.2 GB；下完自动解压并重新检测，中途可以取消。"
    },
    failed: {
      title: "自动下载没成功",
      why: "连接中断，文件校验未通过（已自动重试 2 次）。",
      tip: "可以再试一次；网络不稳时建议改用手动下载安装。"
    },
    perm: {
      title: "需要管理员权限",
      why: "写入安装目录被拒绝：_internal\\cudnn\\bin 需要管理员权限。",
      tip: "点「以管理员身份重试」并在系统弹窗里确认；不想提权就手动把文件放到指定目录。"
    },
    unavailable: {
      title: "暂时不能自动下载",
      why: "后端没有可用的下载源（gpu_pack.download_url 为空），这一版只能手动安装。",
      tip: "按下面三步手动装，装完点「重新检测」。"
    }
  };


  /* ---------------- 设置：两组分类 ----------------
     供应商表只有 name / base_url / api_key / enabled；模型在独立表（一个供应商多个模型）。
     输出上限、超时、并发都不在 Provider 上，所以界面不提供这三个字段。 */
  var PROVIDERS = [
    { id: "deepseek", nm: "DeepSeek", sub: "已启用 · 2 个模型", kind: "provider", builtin: true, type: "官方", enabled: true,
      name: "DeepSeek", base: "https://api.deepseek.com", key: "sk-················3f2a",
      models: [{ name: "deepseek-chat", on: true, ctx: "64K" }, { name: "deepseek-reasoner", on: false, ctx: "64K" }],
      notes: ["默认用它写笔记。"] },
    { id: "openai", nm: "OpenAI", sub: "未启用 · 3 个模型", kind: "provider", builtin: true, type: "官方", enabled: false,
      name: "OpenAI", base: "https://api.openai.com/v1", key: "",
      models: [{ name: "gpt-4o-mini", on: true, ctx: "128K" }, { name: "gpt-4o", on: false, ctx: "128K" }, { name: "o3-mini", on: false, ctx: "200K" }],
      notes: ["o1 / o3 / gpt-5 系列不接受 temperature 与 max_tokens，程序会自动降级重试；失败卡不会显示成「模型错误」。",
        "国内访问需要全局代理（设置 → 下载配置 → 网络代理）。"] },
    { id: "qwen", nm: "通义千问", sub: "已启用 · 2 个模型", kind: "provider", builtin: true, type: "官方", enabled: true,
      name: "Qwen", base: "https://dashscope.aliyuncs.com/compatible-mode/v1", key: "sk-················9c71",
      models: [{ name: "qwen-max", on: true, ctx: "32K" }, { name: "qwen-long", on: false, ctx: "1M" }],
      notes: ["走通义千问的 OpenAI 兼容模式。"] },
    { id: "claude", nm: "Claude", sub: "地址无效 · 需手改", kind: "provider", builtin: true, type: "官方", enabled: false, broken: true,
      name: "Claude", base: "https://", key: "", models: [],
      notes: ["内置地址是坏数据（只有 https://），开箱即不可用，必须手改成可用的 OpenAI 兼容端点。",
        "已列入后端待修复：修内置清单 + 补一次种子迁移（种子只在供应商表为空时执行，老库拿不到新增平台）。"] },
    { id: "gemini", nm: "Gemini", sub: "未启用 · 1 个模型", kind: "provider", builtin: true, type: "官方", enabled: false,
      name: "Gemini", base: "https://generativelanguage.googleapis.com/v1beta/openai/", key: "",
      models: [{ name: "gemini-2.0-flash", on: true, ctx: "1M" }],
      notes: ["Google 的 OpenAI 兼容端点；国内访问需要全局代理。"] },
    { id: "groq", nm: "Groq", sub: "已启用 · 1 个模型", kind: "provider", builtin: true, type: "官方", enabled: true,
      name: "Groq", base: "https://api.groq.com/openai/v1", key: "gsk_············4b2d",
      models: [{ name: "llama-3.3-70b-versatile", on: true, ctx: "128K" }],
      notes: ["它同时是「Groq 转写引擎」的凭据来源：转写引擎按供应商 id = groq 取配置。",
        "自己新建的「Groq」供应商 id 是随机 uuid，不能用于 Groq 转写引擎——要用转写引擎，只能用这一条内置的。"] },
    { id: "ollama", nm: "本地 Ollama", sub: "已启用 · 1 个模型", kind: "provider", builtin: true, type: "本地", enabled: true,
      name: "ollama", base: "http://127.0.0.1:11434/v1", key: "",
      models: [{ name: "qwen2.5:14b", on: true, ctx: "32K" }],
      notes: ["本地模型不需要 API Key。"] },
    { id: "custom", nm: "自建中转", sub: "已启用 · 2 个模型", kind: "provider", builtin: false, type: "聚合", enabled: true,
      name: "自建中转", base: "http://192.168.1.8:3000/v1", key: "sk-················77aa",
      models: [{ name: "openai/gpt-4o-mini", on: true, ctx: "128K" }, { name: "anthropic/claude-3-5-sonnet", on: false, ctx: "200K" }],
      notes: ["聚合平台的模型名通常带前缀（如 openai/gpt-4o），命名规则以中转站为准。",
        "部分聚合平台不支持 temperature 或 max_tokens；程序会自动降级，失败时先看日志。"] },
    { id: "candidates", nm: "待接入平台", sub: "后端未内置 · 9 家", kind: "provider-candidates", list: [] }
  ];

  /* 建议补进内置清单的平台；地址为示例，接入前需逐个核对 */
  var PROVIDER_CANDIDATES = [
    { nm: "豆包（火山方舟）", type: "官方", base: "https://ark.cn-beijing.volces.com/api/v3", note: "火山方舟的 OpenAI 兼容端点" },
    { nm: "智谱 GLM", type: "官方", base: "https://open.bigmodel.cn/api/paas/v4", note: "GLM 系列" },
    { nm: "Moonshot Kimi", type: "官方", base: "https://api.moonshot.cn/v1", note: "长文本" },
    { nm: "MiniMax", type: "官方", base: "https://api.minimax.chat/v1", note: "兼容路径需实测" },
    { nm: "百度千帆", type: "官方", base: "https://qianfan.baidubce.com/v2", note: "千帆 v2 兼容端点" },
    { nm: "硅基流动", type: "聚合", base: "https://api.siliconflow.cn/v1", note: "模型名带 org/ 前缀" },
    { nm: "OpenRouter", type: "聚合", base: "https://openrouter.ai/api/v1", note: "模型名带 openai/ 等前缀；按 key 计费与限流" },
    { nm: "One API / New API", type: "聚合", base: "http://你的中转地址/v1", note: "自建中转，命名规则由中转站决定" },
    { nm: "Azure OpenAI", type: "聚合", base: "https://<资源名>.openai.azure.com/openai/deployments/<部署名>/", note: "路径与官方不同，兼容性需实测" }
  ];

  /* 音频转写配置：五个区块 */
  var TRANS_ITEMS = [
    { id: "engine", nm: "引擎与档位", sub: "全局默认值", kind: "trans-engine" },
    { id: "tiers", nm: "模型档位", sub: "6 档可见 · 2 档隐藏", kind: "trans-tiers" },
    { id: "local", nm: "本地模型目录", sub: "已检测到 2 个可用", kind: "trans-local" },
    { id: "custom", nm: "自定义模型", sub: "1 条登记", kind: "trans-custom" },
    { id: "gpu", nm: "GPU 运行库", sub: "GPU 加速可用", kind: "trans-gpu" }
  ];

  /* 下载配置：逐平台核对凭据。cookie 取值：required 必需 / optional 可选 / dead 保存了不生效 / none 不需要 */
  var DOWNLOAD_ITEMS = [
    { id: "bili", nm: "哔哩哔哩", sub: "Cookie 可选", kind: "dl", cookie: "optional", proxy: false, saved: "已配置（86 字符）",
      need: "想用平台自带字幕时必须填 SESSDATA（不填会提示未配置）；不填只会告警「下载可能失败」，仍会尝试下载。",
      fields: "必填 SESSDATA；建议一起填 bili_jct、DedeUserID",
      steps: ["登录 bilibili.com，随便打开一个视频页。", "按 F12 → Application（应用）→ Cookies → https://www.bilibili.com。",
        "找到 SESSDATA（必须）、bili_jct、DedeUserID，双击 Value 复制。",
        "拼成 SESSDATA=xxx; bili_jct=yyy; DedeUserID=zzz 粘贴到下面，保存。"],
      privacy: "SESSDATA 等同登录凭证，只写本机后端配置，不要截图外发；公共电脑用完点「删除已保存的 Cookie」。" },
    { id: "yt", nm: "YouTube", sub: "必须代理 · Cookie 可选", kind: "dl", cookie: "optional", proxy: true, saved: "",
      need: "国内必须走全局代理（设置 → 下载配置 → 网络代理）。Cookie 用于会员 / 年龄限制 / 需登录的视频：后端会把它写成临时文件交给 yt-dlp，任务结束即清理；公开视频不填也能下。",
      fields: "建议填 SID、HSID、SSID、APISID、SAPISID",
      steps: ["先配代理：到本组最后一项「网络代理」打开开关，填 http://127.0.0.1:7890（端口按你的代理软件改），保存。",
        "页面会显示「当前实际生效」的值；代理同时影响模型调用、在线转写与视频下载。",
        "要下会员 / 需登录视频时再填 Cookie：登录 youtube.com → F12 → Application → Cookies → https://www.youtube.com。",
        "把 SID、HSID、SSID、APISID、SAPISID 拼成 name=value; name=value 粘贴到下面，保存。"],
      privacy: "Cookie 等同登录凭证，只写入本机后端配置；后端落盘为临时文件、任务结束清理。公共电脑用完点「删除已保存的 Cookie」。" },
    { id: "douyin", nm: "抖音", sub: "Cookie 建议填", kind: "dl", cookie: "optional", proxy: false, saved: "已配置（142 字符）",
      need: "msToken 由接口动态获取、签名自动生成，所以不填也可能成功，但成功率下降；风控严、Cookie 有效期短。",
      fields: "建议填 sessionid、ttwid、msToken",
      steps: ["登录 douyin.com。", "按 F12 → Application → Cookies → https://www.douyin.com。",
        "至少复制 sessionid、ttwid、msToken，拼好粘贴保存。", "失败时回来重新复制一次。"],
      privacy: "自动化访问易触发风控，控制频率；Cookie 只写入本机后端配置。" },
    { id: "kuaishou", nm: "快手", sub: "Cookie 可空", kind: "dl", cookie: "optional", proxy: false, saved: "",
      need: "不填也能跑：程序会自动向站点取一份临时 Cookie；填了则优先用你的登录态。",
      fields: "可填 did、kuaishou.server.web_st、userId",
      steps: ["登录 kuaishou.com。", "按 F12 → Application → Cookies → https://www.kuaishou.com。",
        "复制上面三项拼好保存；不填也可以直接用。"],
      privacy: "Cookie 只写入本机后端配置。" },
    { id: "xhs", nm: "小红书", sub: "Cookie 必需", kind: "dl", cookie: "required", proxy: false, saved: "",
      need: "无 Cookie 在发请求前直接报错（xhs_cookie_required），必然失败；风控与登录失效会分别报 xhs_risk_control / xhs_cookie_expired。",
      fields: "必填 web_session、a1（不填必然失败）",
      steps: ["登录 xiaohongshu.com（务必用小号）。", "按 F12 → Application → Cookies → https://www.xiaohongshu.com。",
        "复制 web_session 与 a1，或直接全选整段 Cookie 粘贴保存。", "提示「登录失效」就回来更新一次。",
        "更省事：装浏览器插件 → 在插件「下载配置」页点「从浏览器同步」，免手抄。"],
      privacy: "自动化访问易触发风控，控制频率；Cookie 只写入本机后端配置。" },
    { id: "xyz", nm: "小宇宙", sub: "无需凭据", kind: "dl-none",
      need: "公开页面解析，直接取音频地址；纯音频不下载视频、不截图。需要系统里有 ffmpeg 转 mp3。",
      privacy: "" },
    { id: "local", nm: "本地视频", sub: "无需凭据", kind: "dl-none",
      need: "直接读本地文件并抽首帧做封面；生成页「平台」选「本地文件」上传即可。",
      privacy: "" },
    { id: "proxy", nm: "网络代理", sub: "全局 · 已开启", kind: "dl-proxy" }
  ];

  /* 全局代理：只有一个，作用于模型调用 + 在线转写 + 下载；不是按平台配置 */
  var PROXY = {
    on: true, addr: "http://127.0.0.1:7890",
    effective: "http://127.0.0.1:7890", source: "设置页",
    scope: ["模型调用（OpenAI / Gemini / Groq 等）", "在线转写（Groq）", "视频下载与字幕抓取（yt-dlp）"],
    priority: "优先级：设置页配置 > 环境变量 HTTP_PROXY / HTTPS_PROXY / ALL_PROXY"
  };

  var SETTINGS = {
    model: { group: "读法", name: "模型供应商", sub: "用哪个模型写笔记", kind: "providers", list: PROVIDERS },
    trans: { group: "读法", name: "音频转写配置", sub: "声音怎么变文字、用本机还是云端", kind: "transcriber", list: TRANS_ITEMS },
    download: { group: "读法", name: "下载配置", sub: "各平台要不要登录凭证", kind: "download", list: DOWNLOAD_ITEMS },
    knowledge: {
      group: "读法", name: "知识库", sub: "笔记导出到哪、导出记录", kind: "generic",
      list: [
        { id: "vault", nm: "Obsidian 库", sub: "已连接 · 12 月导出 24 次", fields: [["库目录", "text", "~/Documents/Ray-LLM-Wiki"], ["导出格式", "text", "Markdown + YAML 头"], ["同时导出原文", "text", "开启"], ["文件名规则", "text", "标题-笔记.md / 标题-原文.md"], ["覆盖同名", "text", "追加日期后缀"], ["失败重试", "text", "2 次"]] }
      ]
    },
    app: {
      group: "系统", name: "外观与存储", sub: "长什么样、东西存哪", kind: "generic",
      list: [
        { id: "look", nm: "外观", sub: "日读 / 夜读", fields: [["主题", "text", "跟随系统"], ["阅读字号", "text", "16.5 / 32"], ["版心宽度", "text", "660px"], ["减动效", "text", "跟随系统"], ["语言", "text", "简体中文"], ["界面密度", "text", "标准"]] },
        { id: "store", nm: "存储与清理", sub: "本地磁盘", fields: [["笔记目录", "text", "~/书童/notes"], ["原文目录", "text", "~/书童/verbatim"], ["缓存上限", "text", "2 GB"], ["自动清理", "text", "30 天"]] }
      ]
    },
    monitor: {
      group: "系统", name: "部署监控", sub: "任务耗时、转写成功率、模型调用量", kind: "generic",
      list: [
        { id: "stat", nm: "运行状态", sub: "本机", fields: [["任务耗时分布", "text", "已启用"], ["转写成功率", "text", "已启用"], ["模型调用量", "text", "已启用"], ["统计间隔", "text", "60 秒"]] }
      ]
    },
    about: { group: "系统", name: "关于", sub: "这是什么、谁做的", about: true, kind: "about", list: [] }
  };

  var SET_GROUPS = [
    { grp: "读法", items: [["model", "模型供应商"], ["trans", "音频转写配置"], ["download", "下载配置"], ["knowledge", "知识库"]] },
    { grp: "系统", items: [["app", "外观与存储"], ["monitor", "部署监控"], ["about", "关于"]] }
  ];

  /* 知识库导出记录（设置 → 知识库里展示） */
  var EXPORTS = [
    ["12月21日 09:20", "一个前端工程师的十年", "笔记 + 原文", "成功"],
    ["12月20日 22:10", "一句字幕的十二道工序", "笔记 + 原文", "成功"],
    ["12月19日 18:02", "剧场灯光师：把黑分成七种", "笔记", "失败 · 库目录不可写"]
  ];

  /* 问答：基于笔记与转写，引用来源可展开 */
  var CHAT = [
    { role: "me", text: "她说的「十二道工序」里，哪一道最容易被外行忽略？为什么？" },
    {
      role: "bot",
      text: "是**断句**。她的判断标准不是语法，而是观众读完这一行需要多久：一行最多十四个字，单句停留不少于 1.2 秒。低于这个数，观众要回头，一回头就出戏。",
      sources: ["笔记 · 01 一条字幕要过十二道手", "转写 · 02:38 ~ 03:09"]
    },
    { role: "me", text: "机器翻译进来之后，她觉得被替代的是什么？" },
    {
      role: "bot",
      text: "被替代的是**听写**，不是判断。她列出机器稿三个稳定毛病：把语气词翻成实词、把并列翻成因果、把长句拉得比原句更长。",
      sources: ["笔记 · 03 机器翻译来了之后", "转写 · 27:31 ~ 33:48"]
    }
  ];

  /* 全局搜索面板的索引 */
  var SEARCH_INDEX = [
    { k: "笔记", t: "一句字幕的十二道工序", s: "小宇宙 · 1:29:36 · 12月20日", go: "read" },
    { k: "笔记", t: "县城咖啡馆的三年", s: "哔哩哔哩 · 32:14 · 12月21日", go: "read" },
    { k: "笔记", t: "剧场灯光师：把黑分成七种", s: "抖音 · 41:07 · 12月19日", go: "read" },
    { k: "笔记", t: "一个前端工程师的十年", s: "YouTube · 58:20 · 12月17日", go: "read" },
    { k: "任务", t: "正在转写第 98 段", s: "进行中 · 46%", go: "gen" },
    { k: "任务", t: "转写没有新进展", s: "卡住 · 已 2 分 05 秒", go: "gen" },
    { k: "任务", t: "卡在「转写」阶段", s: "失败 · 缺少 cuDNN 9", go: "gen" },
    { k: "设置", t: "音频转写配置", s: "常用 · 本地 / 云端引擎", go: "set", cat: "trans" },
    { k: "设置", t: "下载配置 → 小红书", s: "常用 · 需 Cookie", go: "set", cat: "download" },
    { k: "设置", t: "知识库", s: "进阶 · Obsidian 导出", go: "set", cat: "knowledge" }
  ];

  /* 原文跳过的四种原因：都不是失败，不能显示成「失败」 */
  var SRC_SKIP = {
    off: { label: "功能被关闭", text: "原文整理在设置里被关掉了，所以这一篇只有笔记。需要的话打开开关后单独重跑原文，不用重新转写。" },
    notext: { label: "图文笔记不需要原文", text: "图文类内容没有连续的口语可整理，原文不生成。笔记不受影响。" },
    short: { label: "转写内容太短", text: "转写只有几百字，整理成书面稿没有意义，原文跳过。笔记不受影响。" },
    toolong: { label: "转写内容超上限", text: "转写超过单次整理的上限，原文跳过。可以先导出转写，或分段重跑原文。" }
  };

  /* 合集：后端 /collections 已就绪，界面只做筛选 */
  var COLLECTIONS = ["待读", "研究素材"];
  var COLLECTION_OF = { ep1: "研究素材", ep4: "研究素材", ep6: "待读", ep7: "待读" };
  LIB.forEach(function (it) { it.collection = COLLECTION_OF[it.id] || ""; });

  /* 无原文的条目写明原因，不只写「无原文」 */
  var SRC_WHY = { ep3: "short", ep8: "off" };
  LIB.forEach(function (it) { if (SRC_WHY[it.id]) it.srcWhy = SRC_WHY[it.id]; });


  /* 首次打开引导页：三步（模型 API → 转写模型 → GPU 加速），全部可跳过；跳过后在设置里补 */
  var ONBOARD = {
    title: "先把书童配好",
    sub: "三步：模型 API、转写模型、GPU 加速（可选）。全部可以跳过，稍后在「设置」里补。",
    skip: "跳过，去设置弄",
    skipNote: "跳过后设置页顶部会列出还没配的项，随时可以回来。看过一次就不会再自动挡在前面。",
    finish: "配好了，开始用",
    steps: [
      { id: "model", nm: "模型 API", ds: "写笔记用哪个模型" },
      { id: "trans", nm: "转写模型", ds: "声音怎么变文字" },
      { id: "gpu", nm: "GPU 加速", ds: "可选 · 没显卡直接跳过" }
    ],
    model: {
      head: "写笔记用哪个模型",
      sub: "填一个 OpenAI 兼容的供应商就行；本地 Ollama 不需要密钥。",
      provs: ["deepseek", "qwen", "openai", "custom", "ollama"],
      keyLabel: "API Key",
      keyPh: "sk-…",
      modelLabel: "模型名",
      modelPh: "如 deepseek-chat / gpt-4o-mini / openai/gpt-4o",
      baseLabel: "接口地址 base_url",
      test: "测试连接",
      testHint: "发一条最小请求验证密钥与地址，不会上传任何笔记或音频。",
      ok: "连接成功 · 可以用它写笔记了",
      noKey: "先填 API Key 再测试（本地 Ollama 除外）",
      noModel: "先填模型名再测试",
      broken: "这个供应商的内置地址是坏数据，换一个或手改地址",
      security: [
        "密钥只写入这台机器的后端配置：前端不保存、不回显明文。",
        "带星号的掩码值不会被写回，保存时不会覆盖原密钥。",
        "测试连接只发一条最小请求；笔记、音频、转写都不会上传到供应商以外的任何地方。",
        "公共电脑上用完，到「设置 → 模型供应商」把这一条的密钥清掉。"
      ]
    },
    trans: {
      head: "声音怎么变文字",
      sub: "默认用本地 Faster Whisper + medium 档：精度与体积的平衡点。下载一次，之后离线可用。",
      autoNote: "点「开始下载」，书童会下完并自动就绪；下载中不影响你先看别的。",
      manualToggle: "手动安装（手把手）",
      manualHead: "手动安装 medium 模型",
      manual: [
        "打开模型页：<code>https://huggingface.co/Systran/faster-whisper-medium</code>（打不开就先到「设置 → 下载配置 → 网络代理」配代理）。",
        "切到页面上的 <b>Files and versions</b>，只下这 4 个文件（点文件名 → 右上角下载图标）：<code>model.bin</code>、<code>config.json</code>、<code>tokenizer.json</code>、<code>vocabulary.txt</code>。不要下 <code>.gitattributes</code>、<code>README.md</code>。",
        "在电脑上新建一个文件夹，名字必须<b>一字不差</b>：<code>models--Systran--faster-whisper-medium</code>",
        "把 4 个文件放进这个文件夹，<b>不要再套一层目录</b>（正确：文件夹里直接是 model.bin）。",
        "把整个文件夹放到下面任一位置：<code>书童安装目录\\models\\</code> 或 <code>D:\\模型\\whisper\\</code>；也可以在「本地模型目录」里填你自己的目录。",
        "回到「设置 → 音频转写配置 → 本地模型目录」，点<b>保存并重新扫描</b>。",
        "验证：「模型档位」表里 medium 那一行从「未下载」变成「已下载」；生成页设备条不再显示「模型未下载」。"
      ],
      faq: [
        "还是显示未下载：目录名写错（必须完全等于 models--Systran--faster-whisper-medium）、文件没放全（缺 model.bin 会被判成不完整）、或文件夹多套了一层。",
        "下载中断：model.bin 约 1.5 GB，用浏览器断点续传，或换网络再下。",
        "提示权限不足：不要放 C:\Program Files\ 下，改放 D:\ 或你的用户目录。",
        "不想下 1.5 GB：换 base（约 150 MB），或改用在线引擎。"
      ],
      safety: "只从 Hugging Face 官方仓库或书童内置下载源取模型；不要从第三方「模型下载站」下文件。",
      alts: [
        { k: "换 base（约 150 MB）", d: "日常够用，下载快" },
        { k: "改用在线引擎", d: "必剪 / 快手不用下载模型，但音频会上传到对方服务器" }
      ]
    },
    gpu: {
      head: "GPU 加速（可选）",
      sub: "有 NVIDIA 显卡才需要；没有显卡直接跳过，本地转写会走 CPU，不会崩。",
      noneNote: "没有检测到 NVIDIA 显卡：这一步不用管，直接跳过。",
      okNote: "运行库齐全，已经在用 GPU。",
      manualHead: "手动安装 cuDNN 9 + cuBLAS 12",
      manual: [
        "打开 NVIDIA 官方下载页并登录（免费账号）：<code>https://developer.nvidia.com/cudnn-downloads</code>",
        "选 <b>Download cuDNN v9.x for CUDA 12.x</b> → 系统选 <b>Windows</b> → 格式选 <b>Zip</b>（别选 exe 安装器，它会改系统环境）。",
        "解压后进入 <code>bin</code> 目录，复制这些文件：<code>cudnn_ops64_9.dll</code>、<code>cudnn_cnn64_9.dll</code>，以及同目录其他 <code>cudnn*.dll</code>。",
        "粘贴到 <code>书童安装目录\\_internal\\cudnn\\bin</code>（没有这个目录就自己新建）。",
        "再下 CUDA Toolkit 12.x 的 Zip（<code>https://developer.nvidia.com/cuda-downloads</code>），把 <code>bin</code> 里的 <code>cublas64_12.dll</code>、<code>cublasLt64_12.dll</code> 复制到 <code>书童安装目录\\_internal\\cublas\\bin</code>。",
        "回到「设置 → 音频转写配置 → GPU 运行库」，点<b>重新检测</b>。",
        "验证：设备从「CPU（缺运行库，已回退）」变成「GPU 加速」。不点重新检测，界面会显示 GPU 而实际仍用 CPU。"
      ],
      faq: [
        "提示权限不足：目标目录在 C:\Program Files\ 下需要管理员权限——右键书童选「以管理员身份运行」，或把书童装到 D:\；也可以改用「加入系统 PATH」方案。",
        "重新检测后仍报缺：确认 DLL 是 9 / 12 版本（cuDNN 8 的文件名是 cudnn_ops_infer64_8.dll，对不上）；然后重启书童再检测一次。",
        "装完 GPU 报错：显卡驱动太旧（建议 ≥ 5xx），先更新驱动。",
        "没有 NVIDIA 显卡：这一步不用管，直接跳过。"
      ],
      safety: "只从 NVIDIA 官网下载 cuDNN / cuBLAS；不要从第三方「驱动下载站」取 DLL。",
      installed: "我已装好，重新检测",
      installedNote: "装完不重新检测，界面会显示 GPU 而实际仍用 CPU。"
    }
  };

  root.PB_DATA = {
    EP: EP, SECTIONS: SECTIONS, SRC: SRC, TR: TR, VERSIONS: VERSIONS,
    STAGES: STAGES, TASKS: TASKS, FAILURES: FAILURES, LIB: LIB,
    PLATFORMS: PLATFORMS, MODELS: MODELS, STYLE_TYPES: STYLE_TYPES, DEPTHS: DEPTHS,
    FORMATS: FORMATS, QUALITY: QUALITY, TIERS: TIERS, VIDEO: VIDEO,
    ENGINES: ENGINES, DEVICES: DEVICES, LANGS: LANGS, TRANS_GLOBAL: TRANS_GLOBAL,
    WHISPER_TIERS: WHISPER_TIERS, FIRST_GUIDE: FIRST_GUIDE, GPU_DL: GPU_DL, ONBOARD: ONBOARD, LOCAL_DIR: LOCAL_DIR, CUSTOM_MODELS: CUSTOM_MODELS, GPU: GPU,
    PROVIDERS: PROVIDERS, PROVIDER_CANDIDATES: PROVIDER_CANDIDATES,
    TRANS_ITEMS: TRANS_ITEMS, DOWNLOAD_ITEMS: DOWNLOAD_ITEMS, PROXY: PROXY,
    SETTINGS: SETTINGS, SET_GROUPS: SET_GROUPS, EXPORTS: EXPORTS,
    SRC_SKIP: SRC_SKIP, COLLECTIONS: COLLECTIONS,
    CHAT: CHAT, SEARCH_INDEX: SEARCH_INDEX
  };
})(window);
