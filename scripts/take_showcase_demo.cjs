/* 界面预览截图（虚拟案例版）：
 * 真实 1.0.6 前端 + Playwright 拦截 API 喂入虚构数据，本机后端数据零接触。
 * 用法：先起 vite dev(3015)，再 NODE_PATH=<playwright> node scripts/take_showcase_demo.cjs
 */
const { chromium } = require('playwright');

const BASE = 'http://localhost:3015';
const OUT = 'D:/个人/2026-个人项目/01-编程解码/11-Pageboy/docs/showcase/assets/';
const MAIN_ID = 'demo-transformer-01';

/* ---------- 虚构数据 ---------- */

const coverSvg = (bg1, bg2, label, title) => `<svg xmlns="http://www.w3.org/2000/svg" width="640" height="360" viewBox="0 0 640 360">
  <defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">
    <stop offset="0" stop-color="${bg1}"/><stop offset="1" stop-color="${bg2}"/>
  </linearGradient></defs>
  <rect width="640" height="360" fill="url(#g)"/>
  <rect x="24" y="24" width="112" height="28" rx="14" fill="rgba(255,255,255,.22)"/>
  <text x="80" y="43" font-size="14" fill="#fff" text-anchor="middle" font-family="sans-serif">${label}</text>
  ${title.split('\n').map((t, i) => `<text x="40" y="${150 + i * 52}" font-size="40" font-weight="700" fill="#fff" font-family="sans-serif">${t}</text>`).join('')}
</svg>`;

const shotSvg = (label) => `<svg xmlns="http://www.w3.org/2000/svg" width="800" height="450" viewBox="0 0 800 450">
  <rect width="800" height="450" fill="#f4f1ea"/>
  <rect x="70" y="90" width="200" height="70" rx="10" fill="#2f2a24"/>
  <rect x="330" y="90" width="200" height="70" rx="10" fill="#7a4a2b"/>
  <rect x="590" y="90" width="140" height="70" rx="10" fill="#9a3b31"/>
  <text x="170" y="132" font-size="22" fill="#fff" text-anchor="middle" font-family="sans-serif">Query</text>
  <text x="430" y="132" font-size="22" fill="#fff" text-anchor="middle" font-family="sans-serif">Key</text>
  <text x="660" y="132" font-size="22" fill="#fff" text-anchor="middle" font-family="sans-serif">Value</text>
  <g stroke="#5a5248" stroke-width="3" fill="none">
    <path d="M170 160 C 170 250, 430 200, 430 250"/>
    <path d="M430 160 C 430 260, 660 210, 660 250"/>
    <path d="M660 160 C 660 270, 400 230, 400 250"/>
  </g>
  <rect x="250" y="250" width="300" height="60" rx="10" fill="#3e5c52"/>
  <text x="400" y="288" font-size="22" fill="#fff" text-anchor="middle" font-family="sans-serif">softmax(QKᵀ/√d)·V</text>
  <text x="770" y="430" font-size="14" fill="#8a8378" text-anchor="end" font-family="sans-serif">${label}</text>
</svg>`;

const now = '2026-12-29T11:19:00';
const day = (d, t) => `2026-12-${d}T${t}:00`;

const docs = [
  {
    document_id: MAIN_ID, task_id: MAIN_ID, video_id: 'BV1demoA01', platform: 'bilibili',
    title: 'Transformer 从零讲起：注意力机制的图解课', duration: 3492,
    cover_url: `${BASE}/covers/c-transformer.svg`, source_url: 'https://www.bilibili.com/video/BV1demoA01',
    summary: '用图解方式拆解注意力机制：Q/K/V 三步打分、多头并行、位置编码与小样本优势。',
    favorite: true, note_style_type: 'general', note_depth: 'standard',
    tags: ['深度学习', '课程笔记'], collections: [], has_verbatim: true, verbatim_status: 'ok',
    char_count: 2418, created_at: now, updated_at: now,
  },
  {
    document_id: 'demo-podcast-02', task_id: 'demo-podcast-02', video_id: 'xyz-demo02', platform: 'xiaoyuzhou',
    title: '对谈：一家独立咖啡馆怎么活过三个经济周期', duration: 5560,
    cover_url: `${BASE}/covers/c-coffee.svg`, source_url: 'https://www.xiaoyuzhoufm.com/episode/demo02',
    summary: '主理人复盘选址、现金流与社区运营：把店做成街区的公共客厅。',
    favorite: false, note_style_type: 'general', note_depth: 'standard',
    tags: ['商业', '播客'], collections: [], has_verbatim: true, verbatim_status: 'ok',
    char_count: 3877, created_at: day('29', '09:12'), updated_at: day('29', '09:12'),
  },
  {
    document_id: 'demo-youtube-03', task_id: 'demo-youtube-03', video_id: 'yt-demo03', platform: 'youtube',
    title: '悬索桥的工程秘密：金门大桥为什么晃不塌', duration: 1455,
    cover_url: `${BASE}/covers/c-bridge.svg`, source_url: 'https://www.youtube.com/watch?v=demo03',
    summary: '从主缆受力到共振阻尼，拆解大跨度悬索桥的抗风设计。',
    favorite: false, note_style_type: 'general', note_depth: 'standard',
    tags: ['工程', '科普'], collections: [], has_verbatim: true, verbatim_status: 'ok',
    char_count: 1902, created_at: day('28', '21:40'), updated_at: day('28', '21:40'),
  },
  {
    document_id: 'demo-heritage-04', task_id: 'demo-heritage-04', video_id: 'BV1demoB04', platform: 'bilibili',
    title: '对话非遗传承人：一把油纸伞的三十年', duration: 2823,
    cover_url: `${BASE}/covers/c-umbrella.svg`, source_url: 'https://www.bilibili.com/video/BV1demoB04',
    summary: '七十二道工序背后的手艺经济学：定价、师徒与作坊的存续。',
    favorite: true, note_style_type: 'general', note_depth: 'standard',
    tags: ['非遗', '访谈'], collections: [], has_verbatim: true, verbatim_status: 'ok',
    char_count: 2650, created_at: day('27', '15:03'), updated_at: day('27', '15:03'),
  },
  {
    document_id: 'demo-local-05', task_id: 'demo-local-05', video_id: 'local-demo05', platform: 'local',
    title: '项目复盘会录音整理', duration: 2120,
    cover_url: `${BASE}/covers/c-review.svg`, source_url: '',
    summary: '进度、接口联调与交付风险三条线的复盘纪要。',
    favorite: false, note_style_type: 'general', note_depth: 'standard',
    tags: ['工作', '复盘'], collections: [], has_verbatim: true, verbatim_status: 'ok',
    char_count: 1568, created_at: day('26', '18:25'), updated_at: day('26', '18:25'),
  },
  {
    document_id: 'demo-kitchen-06', task_id: 'demo-kitchen-06', video_id: 'dy-demo06', platform: 'douyin',
    title: '厨房科学：冷锅冷油为什么不粘', duration: 405,
    cover_url: `${BASE}/covers/c-pan.svg`, source_url: 'https://www.douyin.com/video/demo06',
    summary: '从蛋白质变性与油膜形成，解释冷锅冷油的物理原理。',
    favorite: false, note_style_type: 'general', note_depth: 'standard',
    tags: ['生活', '科普'], collections: [], has_verbatim: true, verbatim_status: 'ok',
    char_count: 742, created_at: day('24', '12:48'), updated_at: day('24', '12:48'),
  },
  {
    document_id: 'demo-xhs-07', task_id: 'demo-xhs-07', video_id: 'xhs-demo07', platform: 'xiaohongshu',
    title: '城市漫步：苏州河沿岸的八个转角', duration: null,
    cover_url: `${BASE}/covers/c-walk.svg`, source_url: 'https://www.xiaohongshu.com/explore/demo07',
    summary: '一条串联仓库改造、桥下空间与老里弄的漫步路线笔记。',
    favorite: false, note_style_type: 'general', note_depth: 'standard',
    tags: ['城市漫步', '图文'], collections: [], has_verbatim: true, verbatim_status: 'ok',
    char_count: 1120, created_at: day('21', '10:30'), updated_at: day('21', '10:30'),
  },
  {
    document_id: 'demo-pasture-08', task_id: 'demo-pasture-08', video_id: 'ks-demo08', platform: 'kuaishou',
    title: '三江源冬牧场纪实：转场前的最后十天', duration: 2330,
    cover_url: `${BASE}/covers/c-pasture.svg`, source_url: 'https://www.kuaishou.com/video/demo08',
    summary: '海拔四千米的冬季转场：草料、水源与牧犬的分工。',
    favorite: false, note_style_type: 'general', note_depth: 'standard',
    tags: ['纪实', '自然'], collections: [], has_verbatim: true, verbatim_status: 'ok',
    char_count: 2015, created_at: day('17', '20:15'), updated_at: day('17', '20:15'),
  },
];

const mainNote = `## 核心观点

注意力机制的本质，是让模型在处理每个词时自动决定「该看哪些词、看多少」。它不是逐句翻译，而是一次全局权衡——这句话也解释了为什么 Transformer 能同时抓住长距离依赖和局部搭配。

## Q、K、V：一次查询的三步

- **Query**：当前词想找什么
- **Key**：每个词能提供什么线索
- **Value**：线索对应的实际内容

三者点积过 softmax 得到权重，再对 Value 加权求和——这就是「分配注意力」的全部数学。[03:42]

![注意力打分示意](http://localhost:3015/covers/shot-attn.svg)

## 多头注意力：同时看几种关系

[08:15] 单头只能捕捉一种关联模式。多头并行后，有的头盯语法、有的头盯语义、有的头盯位置，最后拼接融合，模型才有了「多视角」。

## 位置编码：顺序信息从哪来

[15:30] 自注意力本身不感知词序，必须给每个词叠加位置信息。课程用「乐队座位表」作类比：谁坐哪儿，决定了和声关系。

## 为什么对小数据也友好

[24:08] 注意力的打分是可学习的路由，不依赖人工特征；预训练 + 微调的组合让小样本任务也能复用大模型的「常识」。

## 总结

- 注意力 = 可学习的路由
- 多头 = 多视角并行
- 位置编码 = 顺序的注入方式
- 关键局限：上下文窗口内才算得动`;

const mainVerbatim = `## Transformer 从零讲起：注意力机制的图解课

*Content-[00:00]*

大家好，今天这节课我们只讲一件事：注意力机制。不推公式，全部用图来讲。你只需要带着一个问题听——模型到底是怎么「看」一句话的。

先从一个例子开始。「小明把书放回架子上，因为它有点旧了。」这里的「它」指的是书还是架子？人一眼就知道是书，因为「旧」这个属性更自然地落在书上。模型要做出同样的判断，靠的就是注意力。

注意力做的事情可以拆成三步。第一步，每个词给出一份查询，我们叫它 Query，意思是「我想找什么样的信息」。第二步，每个词同时给出一份索引，叫 Key，意思是「我能提供什么线索」。第三步，线索背后还有实际内容，叫 Value。

拿 Query 去和所有的 Key 做匹配，匹配分数经过 softmax 归一化，就得到了一组权重。权重大，说明这个词和当前词关系密切，应该多看两眼。最后按权重把所有 Value 加权求和，输出就是当前词的新表示。

[08:15]

讲到这儿，你可能已经发现问题：一句话里往往同时存在好几种关系。语法关系、语义关系、位置关系，它们混在一起，一个注意力头是看不过来的。

于是有了多头注意力。我们可以同时开八个头、十六个头，每个头独立学出一套 Query、Key、Value。有的头专门盯主谓一致，有的头盯指代消解，还有的头只看相邻的词。最后把所有头的输出拼接起来，再过一层线性变换融合。

这就像一个小组开会，每个人从自己的角度看同一份材料，最后汇总意见。多头注意力让模型具备了「多视角」。

[15:30]

下一个问题是顺序。自注意力对输入的顺序是完全不敏感的，把一句话的词打乱，注意力分数不变。这显然不对。

解决办法是位置编码。在每个词的向量上叠加一个表示位置的信号，模型就能感知谁在前谁在后。原论文用的是正弦函数，不同频率的组合让每个位置都有独一无二的「座位号」。

后来的方案更直接，比如可学习的位置向量，或者旋转位置编码。思路不同，目的相同：把顺序信息注入进去。

[24:08]

最后说说为什么这套机制对小数据任务也友好。注意力打分本身是可学习的，不依赖人工设计的特征；而大规模预训练让模型先积累了大量常识，下游任务只需要少量样本做微调。

今天的作业有两道题。第一道，手算一个两词句子的注意力权重。第二道，想一想：如果把 softmax 换成硬性选择，只保留分数最高的一个词，会带来什么问题？

下节课我们讲多头注意力的可视化，看看每个头到底学到了什么。`;

const detailOf = (id) => {
  const doc = docs.find((d) => d.document_id === id) || docs[0];
  const isMain = doc.document_id === MAIN_ID;
  return {
    ...doc,
    content: isMain ? mainNote : `## ${doc.title}\n\n（演示数据）这一篇的完整笔记内容在此展示，章节、要点与时间戳与真实生成结果格式一致。`,
    verbatim_content: isMain ? mainVerbatim : `## ${doc.title}\n\n*Content-[00:00]*\n\n（演示数据）这里展示经过书面化整理的完整原文：去口语、规范标点、按段落重排，信息不增删。`,
    verbatim_warnings: [],
    verbatim_ratio: 0.92,
    verbatim_degraded_blocks: [],
    verbatim_file_path: '',
  };
};

const ok = (data) => ({
  status: 200,
  contentType: 'application/json',
  body: JSON.stringify({ code: 0, msg: 'success', data }),
});

/* ---------- 截图流程 ---------- */

async function newPage(ctx, theme) {
  const page = await ctx.newPage();
  await page.addInitScript((t) => {
    localStorage.setItem('pageboy-onboarded', '1');
    localStorage.setItem('pageboy-theme', t);
  }, theme);
  return page;
}

async function goto(page, url) {
  await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.waitForTimeout(7000);
}

(async () => {
  const browser = await chromium.launch({ headless: true, channel: 'msedge' });
  const ctx = await browser.newContext({
    viewport: { width: 1440, height: 900 },
    deviceScaleFactor: 2,
  });

  // 通用放行（先注册，优先级最低）
  await ctx.route('**/api/**', (route) => route.fallback());

  // 任务状态：空队列、无失败 → 首页状态条干净
  await ctx.route(/^.*\/api\/tasks(\?|$).*/, (route) =>
    route.fulfill(ok({ items: [], total: 0, page: 1, pageSize: 20 })));
  await ctx.route(/^.*\/api\/tasks\/batch_status.*/, (route) => route.fulfill(ok({ items: [] })));

  // 文档列表（笔记库 / 首页「最近整理完的」）
  await ctx.route(/^.*\/api\/documents(\?|$).*/, (route) =>
    route.fulfill(ok({ items: docs, total: docs.length, page: 1, pageSize: 50 })));

  // 文档详情（阅读页）
  await ctx.route(/^.*\/api\/documents\/[^/?]+/, (route) => {
    const url = route.request().url();
    const id = decodeURIComponent(url.split('/api/documents/')[1] || '');
    route.fulfill(ok(detailOf(id)));
  });

  // 虚构封面与笔记插图
  const covers = {
    'c-transformer.svg': coverSvg('#3e5c52', '#243c34', 'B站 · 课程', 'Transformer\n注意力机制图解'),
    'c-coffee.svg': coverSvg('#7a4a2b', '#4c2c17', '小宇宙 · 播客', '一家咖啡馆的\n三个经济周期'),
    'c-bridge.svg': coverSvg('#c26a2c', '#8a3f1d', 'YouTube · 科普', '悬索桥为什么\n晃不塌'),
    'c-umbrella.svg': coverSvg('#9a3b31', '#5e211c', 'B站 · 访谈', '一把油纸伞的\n三十年'),
    'c-review.svg': coverSvg('#4a5a78', '#2c3850', '本地 · 录音', '项目复盘会\n录音整理'),
    'c-pan.svg': coverSvg('#b0803a', '#7c5522', '抖音 · 短视频', '冷锅冷油\n为什么不粘'),
    'c-walk.svg': coverSvg('#566b5e', '#33453b', '小红书 · 图文', '苏州河沿岸的\n八个转角'),
    'c-pasture.svg': coverSvg('#46617a', '#273a4c', '快手 · 纪实', '冬牧场转场\n最后十天'),
    'shot-attn.svg': shotSvg('课程截图 · 03:42'),
  };
  await ctx.route(/^.*\/covers\/([a-z-]+\.svg)$/, (route) => {
    const name = route.request().url().match(/covers\/([a-z-]+\.svg)$/)[1];
    if (covers[name]) {
      route.fulfill({ status: 200, contentType: 'image/svg+xml', body: covers[name] });
    } else {
      route.fulfill({ status: 404, body: '' });
    }
  });

  // 1. 首页（浅色）
  let page = await newPage(ctx, 'light');
  await goto(page, `${BASE}/inbox`);
  await page.screenshot({ path: OUT + 'hero-generate.png' });
  console.log('OK hero-generate.png');
  await page.close();

  // 2-3. 阅读页：笔记 / 对照（浅色）
  page = await newPage(ctx, 'light');
  await goto(page, `${BASE}/library/${MAIN_ID}`);
  await page.waitForTimeout(2500);
  await page.screenshot({ path: OUT + 'reading-note.png' });
  console.log('OK reading-note.png');
  const cmp = page.getByText('对照', { exact: true }).first();
  if (await cmp.count()) {
    await cmp.click();
    await page.waitForTimeout(1800);
    await page.screenshot({ path: OUT + 'reading-compare.png' });
    console.log('OK reading-compare.png');
  } else {
    console.log('WARN: 对照 tab not found');
  }
  await page.close();

  // 4. 夜读模式：阅读页（暗色）
  page = await newPage(ctx, 'dark');
  await goto(page, `${BASE}/library/${MAIN_ID}`);
  await page.waitForTimeout(2000);
  await page.screenshot({ path: OUT + 'reading-dark.png' });
  console.log('OK reading-dark.png');
  await page.close();

  // 5. 思维导图（浅色）
  page = await newPage(ctx, 'light');
  await goto(page, `${BASE}/library/${MAIN_ID}`);
  const mm = page.getByText('导图', { exact: true }).first();
  if (await mm.count()) {
    await mm.click();
    await page.waitForTimeout(2500);
    await page.screenshot({ path: OUT + 'mindmap.png' });
    console.log('OK mindmap.png');
  } else {
    console.log('WARN: 导图 tab not found');
  }
  await page.close();

  // 6. 笔记库（浅色）
  page = await newPage(ctx, 'light');
  await goto(page, `${BASE}/library`);
  await page.screenshot({ path: OUT + 'library.png' });
  console.log('OK library.png');
  await page.close();

  await browser.close();
  console.log('DONE');
})();
