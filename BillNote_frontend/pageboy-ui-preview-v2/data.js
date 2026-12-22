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
      log: ["12:04 解析链接完成", "12:05 下载音频 128kbps", "12:18 转写开始 · fast-whisper large-v3", "12:20 已转写 98 / 214 段", "12:21 原文按块切分，等待转写完成"],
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
    { v: "brief", label: "精简", range: "300~600 字" },
    { v: "standard", label: "标准", range: "800~1,800 字" },
    { v: "deep", label: "详细", range: "2,000~4,000 字" }
  ];
  var FORMATS = [
    { v: "toc", label: "目录", on: true },
    { v: "summary", label: "要点总结", on: true },
    { v: "link", label: "原片跳转", on: true },
    { v: "screenshot", label: "原片截图", on: false }
  ];
  var TRANSCRIBE = [
    ["转写引擎", "跟随全局（Fast-Whisper · 本地）"],
    ["模型档位", "large-v3"],
    ["设备", "自动（有 GPU 用 GPU）"],
    ["语言", "自动检测"]
  ];

  /* 设备状态条：本次使用什么 + 为什么 */
  var DEVICE = {
    tone: "gpu",
    label: "GPU 加速",
    reason: "检测到 NVIDIA 显卡与 CUDA 12 运行库，转写走 GPU。",
    detail: ["显卡：NVIDIA GeForce RTX 4060", "显存：8,192 MB", "驱动：566.14", "缓存：42 秒前"],
    missing: [],
    checked: ["C:\\Windows\\System32\\cudnn64_9.dll", "C:\\Program Files\\NVIDIA\\CUDNN\\v9\\bin"],
    link: "打开「音频转写配置」"
  };

  /* ---------------- 设置：三组分类 ---------------- */
  var SETTINGS = {
    model: {
      group: "读法", name: "模型供应商", sub: "用哪个模型写、默认怎么写",
      list: [
        { id: "deepseek", nm: "DeepSeek", sub: "默认 · deepseek-chat", fields: [["供应商名称", "text", "DeepSeek"], ["接口地址", "text", "api.deepseek.com/v1"], ["默认模型", "text", "deepseek-chat"], ["API Key", "password", "sk-················3f2a"], ["最大输出", "text", "8192"], ["超时", "text", "60 秒"]] },
        { id: "openai", nm: "OpenAI", sub: "未启用", fields: [["供应商名称", "text", "OpenAI"], ["接口地址", "text", "api.openai.com/v1"], ["默认模型", "text", "gpt-4o-mini"], ["API Key", "password", ""], ["最大输出", "text", "8192"], ["超时", "text", "60 秒"]] },
        { id: "qwen", nm: "通义千问", sub: "已配置 · qwen-max", fields: [["供应商名称", "text", "通义千问"], ["接口地址", "text", "dashscope.aliyuncs.com/compatible-mode/v1"], ["默认模型", "text", "qwen-max"], ["API Key", "password", "sk-················9c71"], ["最大输出", "text", "6144"], ["超时", "text", "60 秒"]] },
        { id: "ollama", nm: "本地 Ollama", sub: "127.0.0.1:11434", fields: [["供应商名称", "text", "本地 Ollama"], ["接口地址", "text", "127.0.0.1:11434/v1"], ["默认模型", "text", "qwen2.5:14b"], ["API Key", "password", "不需要"], ["最大输出", "text", "4096"], ["超时", "text", "120 秒"]] }
      ]
    },
    trans: {
      group: "读法", name: "音频转写配置", sub: "声音怎么变文字、用本机还是云端",
      list: [
        { id: "fw", nm: "Fast-Whisper", sub: "本地 · large-v3", fields: [["设备", "text", "NVIDIA GPU（cuda）"], ["模型档位", "text", "large-v3"], ["计算精度", "text", "float16"], ["语言", "text", "中文（自动检测）"], ["单段最短时长", "text", "0.8 秒"], ["并发", "text", "2"]] },
        { id: "groq", nm: "Groq", sub: "云端 · whisper-large-v3", fields: [["接口地址", "text", "api.groq.com/openai/v1"], ["模型", "text", "whisper-large-v3"], ["API Key", "password", "gsk_············4b2d"], ["语言", "text", "中文"], ["并发切片", "text", "4"], ["超时", "text", "60 秒"]] },
        { id: "bcut", nm: "必剪", sub: "云端 · 中文优化", fields: [["接口地址", "text", "member.bilibili.com/studio/bcut"], ["模型", "text", "中文通用"], ["Cookie", "password", "已保存 · 12月18日"], ["语种", "text", "中文"], ["并发", "text", "2"], ["超时", "text", "60 秒"]] }
      ]
    },
    download: {
      group: "读法", name: "下载配置", sub: "视频怎么取下来、画质与登录态",
      list: [
        { id: "bili", nm: "哔哩哔哩", sub: "免登录 · 1080P", fields: [["Cookie", "password", "未填写"], ["画质偏好", "text", "1080P"], ["下载目录", "text", "~/书童/downloads"], ["优先取字幕", "text", "开启"], ["失败重试", "text", "2 次"], ["并发", "text", "2"]] },
        { id: "xhs", nm: "小红书", sub: "需 Cookie", fields: [["Cookie", "password", "未填写"], ["图文识别", "text", "交给后端判断"], ["下载目录", "text", "~/书童/downloads"], ["失败重试", "text", "2 次"], ["并发", "text", "1"], ["超时", "text", "60 秒"]] },
        { id: "yt", nm: "YouTube", sub: "需代理", fields: [["代理地址", "text", "127.0.0.1:7890"], ["画质偏好", "text", "1080P"], ["字幕语言", "text", "zh-Hans"], ["失败重试", "text", "2 次"], ["并发", "text", "2"], ["超时", "text", "60 秒"]] },
        { id: "local", nm: "本地文件", sub: "mp4 / mov / m4a", fields: [["默认目录", "text", "~/书童/local"], ["音轨优先", "text", "开启"], ["抽帧间隔", "text", "10% 处"], ["失败重试", "text", "2 次"], ["并发", "text", "2"], ["超时", "text", "60 秒"]] }
      ]
    },
    knowledge: {
      group: "读法", name: "知识库", sub: "笔记导出到哪、导出记录",
      list: [
        { id: "vault", nm: "Obsidian 库", sub: "已连接 · 12 月导出 24 次", fields: [["库目录", "text", "~/Documents/Ray-LLM-Wiki"], ["导出格式", "text", "Markdown +  YAML 头"], ["同时导出原文", "text", "开启"], ["文件名规则", "text", "标题-笔记.md / 标题-原文.md"], ["覆盖同名", "text", "追加日期后缀"], ["失败重试", "text", "2 次"]] }
      ]
    },
    app: {
      group: "系统", name: "外观与存储", sub: "长什么样、东西存哪",
      list: [
        { id: "look", nm: "外观", sub: "日读 / 夜读", fields: [["主题", "text", "跟随系统"], ["阅读字号", "text", "16.5 / 32"], ["版心宽度", "text", "660px"], ["减动效", "text", "跟随系统"], ["语言", "text", "简体中文"], ["界面密度", "text", "标准"]] },
        { id: "store", nm: "存储与清理", sub: "本地磁盘", fields: [["笔记目录", "text", "~/书童/notes"], ["原文目录", "text", "~/书童/verbatim"], ["缓存上限", "text", "2 GB"], ["自动清理", "text", "30 天"], ["并发", "text", "2"], ["超时", "text", "60 秒"]] }
      ]
    },
    monitor: {
      group: "系统", name: "部署监控", sub: "任务耗时、转写成功率、模型调用量",
      list: [
        { id: "stat", nm: "运行状态", sub: "本机", fields: [["任务耗时分布", "text", "已启用"], ["转写成功率", "text", "已启用"], ["模型调用量", "text", "已启用"], ["统计间隔", "text", "60 秒"], ["并发", "text", "2"], ["超时", "text", "60 秒"]] }
      ]
    },
    about: { group: "系统", name: "关于", sub: "这是什么、谁做的", about: true, list: [] }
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

  root.PB_DATA = {
    EP: EP, SECTIONS: SECTIONS, SRC: SRC, TR: TR, VERSIONS: VERSIONS,
    STAGES: STAGES, TASKS: TASKS, FAILURES: FAILURES, LIB: LIB,
    PLATFORMS: PLATFORMS, MODELS: MODELS, STYLE_TYPES: STYLE_TYPES, DEPTHS: DEPTHS,
    FORMATS: FORMATS, TRANSCRIBE: TRANSCRIBE, DEVICE: DEVICE,
    SETTINGS: SETTINGS, SET_GROUPS: SET_GROUPS, EXPORTS: EXPORTS,
    CHAT: CHAT, SEARCH_INDEX: SEARCH_INDEX
  };
})(window);
