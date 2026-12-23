/* 书童 Pageboy · 界面确认稿 v2 · 交互脚本
   仅用于界面评审：假数据、无网络请求、不接后端、不改运行时标识。
   优先级：功能完整 > 交互顺畅 > 视觉统一。 */
(function () {
  "use strict";
  var D = window.PB_DATA, EP = D.EP;

  /* ---------------- 首启标记：与真实代码 OnboardingGuard 同一套语义 ---------------- */
  var ONBOARD_KEY = "pageboy-onboarded";
  function onboardSeen() { try { return localStorage.getItem(ONBOARD_KEY) === "1"; } catch (e) { return false; } }
  function markOnboardSeen() { try { localStorage.setItem(ONBOARD_KEY, "1"); } catch (e) {} }
  function clearOnboardSeen() { try { localStorage.removeItem(ONBOARD_KEY); } catch (e) {} }

  /* ---------------- 状态 ---------------- */
  var state = {
    page: "gen", mode: "note", mindmap: false, docId: "ep1", verIdx: 0,
    exportOpen: false, moreOpen: false, doneBar: false, readPct: 62, threadFirst: true, _readPx: 0,
    srcOverride: "ok", srcSkip: "short", srcSheet: false,
    /* 生成页 */
    platform: "小宇宙", genUrl: "https://www.xiaoyuzhoufm.com/episode/6a1f……",
    genHint: "", genMismatch: "", genUpload: "", deviceOpen: false, logOpen: false, gpu: "ok",
    /* GPU 四态：ok 完整 / missing 有显卡缺运行库 / none 无显卡 / fail 检测失败；gpuDl 为自动下载反馈 */
    gpuDl: "", gpuManual: null, gpuPct: 0,
    /* 首次打开引导页：step 1 模型 API / 2 转写模型 / 3 GPU / 4 汇总；skipped 表示跳过 */
    ob: { step: 1, prov: "deepseek", key: "", model: "", base: "", tested: null, skipped: false, done: false },
    obManual: false,
    /* 自动下载是否有源：后端 gpu_pack.download_url 目前为空，默认 false；评审开关可切到「有」 */
    gpuSrc: false,
    taskState: "idle", failKey: "model", progress: 46,
    /* 读法：默认值与真实表单 makeDefaultValues() 对齐（format 默认空、quality medium、video_interval 6、grid 2×2） */
    dufa: {
      model: "deepseek-chat", type: "general", depth: "standard",
      formats: { toc: false, summary: false, link: false, screenshot: false },
      quality: "medium", tier: "standard",
      video: false, videoInterval: D.VIDEO.interval, grid: D.VIDEO.grid.slice(),
      extras: "",
      engine: "", size: "", device: "auto", lang: "auto"
    },
    histQuery: "", histFilter: "all",
    /* 笔记库 */
    libview: "card", keyword: "", filter: "all", lplatform: "all", ltype: "all", ldepth: "all",
    lrange: "all", ltag: "all", lcol: "all", sort: "new", batch: false, selected: {}, lpage: 1,
    /* 设置 */
    cat: "model", item: "deepseek", dirty: 0,
    /* 设置 · 音频转写：全局值可改，档位状态可流转 */
    trans: { engine: D.TRANS_GLOBAL.engine, size: D.TRANS_GLOBAL.size, device: D.TRANS_GLOBAL.device, lang: D.TRANS_GLOBAL.lang },
    todoClosed: false, /* 「还没配」一行提示被关掉后不再出现 */
    tiers: D.WHISPER_TIERS.map(function (t) { return { v: t.v, state: t.state, error: t.error || "" }; }),
    tierHidden: false, localDir: D.LOCAL_DIR.value, scanOpen: false, rescan: 0,
    customModels: D.CUSTOM_MODELS.map(function (m) { return { id: m.id, name: m.name, target: m.target, kind: m.kind }; }),
    /* 设置 · 下载：Cookie 保存状态与教程展开 */
    cookie: {}, cookieOpen: {}, proxy: { on: D.PROXY.on, addr: D.PROXY.addr },
    /* 设置 · 供应商：模型表可增删启用，测试连接有结果 */
    provModels: {}, testResult: {}, newModel: "", newProvider: false,
    /* 全局 */
    night: false, narrow: false, degraded: false, paletteOpen: false, palQuery: "",
    trQuery: "", chatOpen: false
  };
  D.DOWNLOAD_ITEMS.forEach(function (it) { if (it.saved) state.cookie[it.id] = it.saved; });
  D.PROVIDERS.forEach(function (p) {
    if (p.models) state.provModels[p.id] = p.models.map(function (m) { return { name: m.name, on: m.on, ctx: m.ctx }; });
  });

  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };
  var esc = function (s) { return String(s == null ? "" : s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/"/g, "&quot;"); };
  var fmt = function (n) { return String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ","); };
  function toast(msg) {
    var el = $("#toast"); el.textContent = msg; el.setAttribute("data-show", "true");
    clearTimeout(el._t); el._t = setTimeout(function () { el.setAttribute("data-show", "false"); }, 2600);
  }

  /* ---------------- 派生数据 ---------------- */
  var HIST = D.TASKS.map(function (t) {
    return { id: t.id, title: t.title, platform: t.platform, state: t.state, progress: t.progress,
      when: "今天", dur: "—", ver: 1, note: t.now, stage: t.stage, now: t.now };
  }).concat([
    { id: "h1", title: "播客剪辑师的手感", platform: "小宇宙", state: "done", progress: 100, when: "12月15日", dur: "26:53", ver: 1, note: "2,110 字 · 原文 9 段" },
    { id: "h2", title: "旧书店的第二次开张", platform: "小红书", state: "done", progress: 100, when: "12月09日", dur: "47:36", ver: 2, note: "3,610 字 · 原文 14 段" }
  ]);
  var STATE_LABEL = { queued: "排队", running: "进行中", stalled: "卡住", failed: "失败", done: "已完成" };
  var STATE_CHIP = { queued: "info", running: "info", stalled: "warn", failed: "danger", done: "ok" };
  var SRC_LABEL = { ok: "有原文", partial: "部分兜底", failed: "原文失败", none: "无原文" };
  var SRC_CHIP = { ok: "ok", partial: "warn", failed: "danger", none: "" };
  var PAGE_SIZE = 6;

  function curDoc() {
    for (var i = 0; i < D.LIB.length; i++) if (D.LIB[i].id === state.docId) return D.LIB[i];
    return D.LIB[0];
  }
  function curTask() {
    if (state.taskState === "idle") return null;
    for (var i = 0; i < D.TASKS.length; i++) if (D.TASKS[i].state === state.taskState) return D.TASKS[i];
    return D.TASKS[0];
  }
  /* 读法里的模型下拉：只列「已启用供应商 × 已启用模型」，与设置页的模型表同源 */
  function modelOptions() {
    var out = [];
    D.PROVIDERS.forEach(function (p) {
      if (!p.enabled || p.broken) return;
      (state.provModels[p.id] || []).forEach(function (m) {
        if (m.on) out.push({ v: m.name, label: m.name + " · " + p.nm });
      });
    });
    return out;
  }
  function engineOf(v) {
    for (var i = 0; i < D.ENGINES.length; i++) if (D.ENGINES[i].v === v) return D.ENGINES[i];
    return null;
  }
  function engineLabel(v) { var e = engineOf(v); return e ? e.label : v; }
  /* 引擎短名：去掉标签末尾的括号注释，避免再拼「（本地）」时重复 */
  function engineName(v) { var e = engineOf(v); return e ? e.label.replace(/（[^）]*）$/, "") : v; }
  function engineLocal(v) { var e = engineOf(v); return !!(e && e.local); }
  /* 篇幅上限：基准 16 分钟，超过后 scale = min(3, sqrt(T/16))；密度下限随深度取 60/90/120 字每分钟 */
  function scaleOf(sec) { return Math.min(3, Math.sqrt(sec / 60 / 16)); }
  function depthEst(d) {
    var s = scaleOf(EP.durSec);
    return { lo: Math.round(d.lo * s), hi: Math.round(d.hi * s), need: Math.round(d.density * EP.durSec / 60), scale: s };
  }
  function curDepth() {
    for (var i = 0; i < D.DEPTHS.length; i++) if (D.DEPTHS[i].v === state.dufa.depth) return D.DEPTHS[i];
    return D.DEPTHS[1];
  }
  var TIER_STATE_LABEL = { ready: "已下载", downloading: "下载中", failed: "下载失败", missing: "未下载" };
  var TIER_STATE_CHIP = { ready: "ok", downloading: "info", failed: "danger", missing: "" };
  function tierState(v) {
    for (var i = 0; i < state.tiers.length; i++) if (state.tiers[i].v === v) return state.tiers[i];
    return null;
  }
  /* 默认档位还没下载：本地引擎 + 档位未就绪 → 需要首次引导（已拍板：默认 medium + 引导下载，不静默降级 tiny） */
  function needModel() {
    var t = state.trans;
    if (!engineLocal(t.engine)) return false;
    var st = tierState(t.size);
    return !!st && st.state !== "ready";
  }
  /* 自动下载加速包：进度条原地更新，不整页重绘；完成后自动重新检测 */
  var gpuTimer = null;
  function startGpuDownload() {
    clearInterval(gpuTimer);
    state.gpuDl = "downloading"; state.gpuPct = 0; state.gpuManual = null;
    render();
    toast("开始下载 " + D.GPU.pack.name + "（演示稿不下载任何文件）");
    gpuTimer = setInterval(function () {
      state.gpuPct = Math.min(100, state.gpuPct + 20);
      var bar = $("#gpuBar");
      if (bar) bar.style.width = state.gpuPct + "%";
      if (state.gpuPct >= 100) {
        clearInterval(gpuTimer);
        state.gpuDl = ""; state.gpu = "ok"; state.gpuPct = 0;
        render();
        toast("加速包装好了 · 已重新检测，GPU 加速可用");
      }
    }, 520);
  }
  /* 档位下拉顺序 = 后端解析优先级：本地目录 > 自定义登记 > 内置映射；同名只留一条 */
  function tierOptions() {
    var out = [], seen = {};
    var push = function (v, label) { if (!seen[v]) { seen[v] = 1; out.push({ v: v, label: label }); } };
    D.LOCAL_DIR.found.forEach(function (f) { if (f.ok) push(f.name, f.name + " · 本地已就绪"); });
    state.customModels.forEach(function (m) { push(m.name, m.name + " · 自定义登记"); });
    D.WHISPER_TIERS.forEach(function (t) {
      if (!t.visible && !state.tierHidden) return;
      var st = tierState(t.v);
      push(t.v, t.v + " · " + TIER_STATE_LABEL[st.state] + (t.size !== "—" ? " · " + t.size : ""));
    });
    return out;
  }
  /* 导出文件名清洗：去掉文件系统非法字符，避免保存失败 */
  function safeFile(s) {
    var v = String(s == null ? "" : s).replace(/[\\/:*?"<>|]/g, "-").replace(/\s+/g, " ").replace(/^\.+/, "").trim();
    return (v || "未命名").slice(0, 80);
  }
  /* 全局搜索索引：笔记 + 任务 + 每一个设置项（不是手写的三条） */
  function buildIndex() {
    var rows = [];
    D.LIB.forEach(function (it) {
      rows.push({ k: "笔记", t: it.t, s: it.platform + " · " + it.dur + " · " + it.d + " · " + SRC_LABEL[it.srcState],
        go: "read", id: it.id });
    });
    D.TASKS.forEach(function (t) {
      rows.push({ k: "任务", t: t.title, s: STATE_LABEL[t.state] +
        (t.state === "running" || t.state === "stalled" ? " · " + t.progress + "%" : "") + " · " + t.now,
        go: "gen", task: t.state });
    });    Object.keys(D.SETTINGS).forEach(function (cat) {
      var c = D.SETTINGS[cat];
      if (!c.list.length) { rows.push({ k: "设置", t: c.name, s: c.group + " · " + c.sub, go: "set", cat: cat }); return; }
      c.list.forEach(function (it) {
        rows.push({ k: "设置", t: c.name + " → " + it.nm, s: c.group + " · " + it.sub, go: "set", cat: cat, item: it.id });
      });
    });
    return rows;
  }
  var INDEX = buildIndex();

  /* ---------------- 小组件 ---------------- */
  function thumb(it) {
    return '<div class="thumb"><i class="t1"></i><i class="t2"></i><i class="t3"></i><i class="t4"></i><i class="t5"></i>' +
      '<span class="idx">' + it.idx + '</span><span class="dur num">' + it.dur + '</span>' +
      (it.fav ? '<span class="fav" data-on="true" title="已收藏">★</span>' : "") + "</div>";
  }
  function cardStat(it) { return it.dur + " → " + fmt(it.chars) + " 字"; }
  function tagRow(it) {
    if (!it.tags || !it.tags.length) return "";
    return '<div class="tags">' + it.tags.map(function (t) { return '<span class="chip">' + t + "</span>"; }).join("") + "</div>";
  }
  function srcParas(id, markLast) {
    return '<div class="paras"' + (id ? ' id="' + id + '"' : "") + ">" + D.SRC.map(function (p, i) {
      var raw = markLast && i >= D.SRC.length - 3;
      return '<p class="para' + (raw ? " is-raw" : "") + '" data-act="para" data-i="' + i + '"><a class="ts">' + p[0] + "</a>" + p[1] +
        (raw ? '<span class="raw-tag">原始转写 · 未校对</span>' : "") + "</p>";
    }).join("") + "</div>";
  }
  function srcAvailable() { return state.srcOverride === "ok"; }
  function srcNotice() {
    var f = state.srcOverride === "failed";
    return '<div class="notice ' + (f ? "danger" : "warn") + '" style="margin-top:20px"><span>' +
      (f ? "转写已保存，原文没有整理成功。笔记不受影响。对照不可用。"
         : "原文有 3 块没有达到质量门槛，已兜底为轻度清洗，这些段落标为「原始转写 · 未校对」。对照不可用。") +
      '</span><button class="btn btn-outline btn-sm" data-act="open-transcript">查看转写</button>' +
      (f ? '<button class="btn btn-outline btn-sm" data-act="src-retry">重新整理原文</button>' : "") + "</div>";
  }
  function noteBody() {
    return D.SECTIONS.map(function (s) {
      return '<h2 id="' + s.id + '"><span class="no">' + s.no + "</span>" + s.title + "</h2>" + s.html;
    }).join("");
  }
  function noteLabel() { return "笔记 · 书童整理 · " + fmt(EP.chars) + " 字 · " + EP.sections + " 节"; }
  function srcLabel() { return "原文 · 书面稿 · 已去口水、补标点、分段 · " + EP.srcParas + " 段"; }
  function depthByLabel(label) {
    for (var i = 0; i < D.DEPTHS.length; i++) if (D.DEPTHS[i].label === label) return D.DEPTHS[i];
    return D.DEPTHS[1];
  }
  /* 生成完成后把机器判定结果还给用户：字数、密度、截图数、是否触及输出上限 */
  function measureBar(doc) {
    var d = depthByLabel(doc.depth);
    var minutes = EP.durSec / 60;
    var per = Math.round(EP.chars / minutes);
    var need = Math.round(d.density * minutes);
    var thin = per < d.density;
    return '<div class="measure"><div class="kv">' +
      "<span>正文 <b class=\"num\">" + fmt(EP.chars) + "</b> 字</span>" +
      "<span>平均 <b class=\"num\">" + per + "</b> 字/分钟</span>" +
      "<span>截图 <b class=\"num\">" + d.quota + "</b> 张</span>" +
      "<span>未触及输出上限</span></div>" +
      (thin
        ? '<div class="measure-warn"><span>偏薄：按「' + d.label + "」应达到 " + fmt(need) + " 字（" + d.density +
          " 字/分钟），实际 " + fmt(EP.chars) + " 字。篇幅上限与密度下限在长视频上互相矛盾，这是后端待修项。</span>" +
          '<button class="btn btn-outline btn-sm" data-act="deeper">用更深的深度重写</button></div>'
        : "") + "</div>";
  }
  function zhuFill() {
    return '<span class="zhu-track"></span><span class="zhu' + (state.threadFirst ? " zhu-first" : "") +
      '" id="readFill" style="height:0px"></span>';
  }
  function fieldRow(f) {
    var val = esc(f[2] || "");
    return '<div class="field"><label>' + f[0] + '</label><input type="' + (f[1] === "password" ? "password" : "text") +
      '" value="' + val + '" aria-label="' + f[0] + '"></div>';
  }

  /* ---------------- 顶部：降级条 / 任务状态条 ---------------- */
  function renderDegraded() {
    var slot = $("#degradedSlot");
    if (!state.degraded) { slot.innerHTML = ""; return; }
    slot.innerHTML = '<div class="degraded"><span>暂时读不到任务与笔记数据，当前展示的是本地缓存。网络或后端恢复后会自动同步。</span>' +
      '<button class="btn btn-outline btn-sm" data-act="retry-sync">重试</button></div>';
  }
  function renderTaskbar() {
    var bar = $("#taskbar");
    if (state.page !== "gen") { bar.style.display = "none"; return; }
    bar.style.display = "flex";
    /* 任务状态条：只显示进行中与失败，点开是抽屉；不当导航用 */
    var open = D.TASKS.filter(function (t) { return t.state === "queued" || t.state === "running" || t.state === "stalled"; }).length;
    var fail = D.TASKS.filter(function (t) { return t.state === "failed"; }).length;
    var t = curTask();
    var head = open
      ? '<span class="dot now breathe"></span><span class="t-caption">进行中 ' + open + (t ? " · " + t.now : "") + "</span>"
      : '<span class="dot"></span><span class="t-caption">没有进行中的任务</span>';
    var failSeg = fail
      ? '<span class="sep"></span><span class="dot fail"></span><span class="t-caption">失败 ' + fail + " · " + D.FAILURES[state.failKey].what + "</span>"
      : "";
    bar.innerHTML = '<button class="taskbar-btn" data-act="open-tasks" aria-label="打开任务抽屉">' +
      head + failSeg + '<span class="tail t-caption">任务 ▸</span></button>';
  }

  /* ---------------- 1 · 生成页 ---------------- */
  /* 自动下载是否有源：后端 gpu_pack.download_url 为空时不可用，此时直接给手动安装与重新检测 */
  function autoAvailable() { return state.gpuSrc; }
  /* 手动步骤是否展开：用户主动展开，或自动下载根本不可用（不把用户挡在折叠后面） */
  function manualShown() {
    if (state.gpu !== "missing") return false;
    if (state.gpuManual === null) return !autoAvailable();
    return state.gpuManual;
  }
  function gpuFixActions() {
    if (state.gpu !== "missing" || state.gpuDl) return "";
    var p = D.GPU.pack, h = "";
    if (autoAvailable()) {
      h += '<button class="btn btn-outline btn-sm" data-act="gpu-dl">自动下载 ' + p.name + "（" + p.size + "）</button>";
    } else {
      h += '<span class="t-caption">自动下载暂不可用：' + p.urlNote + "</span>";
    }
    return h + '<button class="btn btn-quiet btn-sm" data-act="gpu-manual">' +
      (manualShown() ? "收起手动步骤" : "手动下载安装") + "</button>";
  }
  /* GPU 四态的正文：none 不提缺库不给下载，fail 给排查步骤，missing 才列缺失项与影响 */
  function gpuBody(g) {
    var h = "";
    if (state.gpu === "missing") {
      h += '<p class="t-caption">缺少的运行库与影响：</p><ul class="gpu-missing">' +
        g.missing.map(function (m) {
          return "<li><b>" + m.name + "</b>（" + m.files + "）：" + m.impact + "</li>";
        }).join("") + "</ul>";
    }
    if (state.gpu === "none" && g.noneNote) h += '<p class="t-caption">' + g.noneNote + "</p>";
    if (state.gpu === "fail") {
      h += '<p class="t-caption">' + g.failHint + "</p>" + notes(g.failManual);
    }
    if (g.checked.length) {
      h += '<p class="t-caption">已检查的目录：</p><ul class="paths">' +
        g.checked.map(function (p) { return "<li>" + p + "</li>"; }).join("") + "</ul>";
    }
    return h;
  }
  /* 手动安装提示：自动下载不可用、失败、权限不足，或用户主动选择手动时才展开 */
  function gpuManualSteps() {
    var p = D.GPU.pack, g = D.ONBOARD.gpu;
    return '<div class="gpu-manual"><div class="sub-head">' + g.manualHead + "（手把手）</div>" +
      '<ol class="steps">' + g.manual.map(function (s) { return "<li>" + s + "</li>"; }).join("") + "</ol>" +
      '<p class="t-caption">放置位置：' + p.targets.join("；") + "。" + p.alt + "。</p>" +
      '<div class="sub-head">常见问题</div>' + notes(g.faq) +
      '<p class="t-caption">' + g.safety + "</p>" +
      '<div class="kv-row" style="margin-top:10px">' +
      '<button class="btn btn-outline btn-sm" data-act="gpu-installed">' + g.installed + "</button>" +
      '<span class="t-caption">' + g.installedNote + "</span></div></div>";
  }
  /* 转写模型手动安装（手把手）：引导页与设置 · 模型档位共用 */
  function modelManualSteps() {
    var t = D.ONBOARD.trans;
    return '<div class="gpu-manual"><div class="sub-head">' + t.manualHead + "（手把手）</div>" +
      '<ol class="steps">' + t.manual.map(function (s) { return "<li>" + s + "</li>"; }).join("") + "</ol>" +
      '<div class="sub-head">常见问题</div>' + notes(t.faq) +
      '<p class="t-caption">' + t.safety + "</p></div>";
  }
  /* 自动下载反馈：进行中给进度与取消；失败 / 权限不足 / 无下载源给原因、重试与手动入口 */
  function gpuDownloadBox() {
    if (state.gpu !== "missing" || !state.gpuDl) return "";
    var d = D.GPU_DL[state.gpuDl];
    if (state.gpuDl === "downloading") {
      return '<div class="gpu-dl"><b>' + d.title + "</b>" +
        '<div class="bar"><i id="gpuBar" style="width:' + state.gpuPct + '%"></i></div>' +
        '<p class="t-caption">' + d.note + "</p>" +
        '<div class="kv-row" style="margin-top:10px">' +
        '<button class="btn btn-quiet btn-sm" data-act="gpu-dl-cancel">取消下载</button></div></div>';
    }
    var acts = "";
    if (state.gpuDl === "perm") acts += '<button class="btn btn-outline btn-sm" data-act="gpu-admin">以管理员身份重试</button>';
    if (state.gpuDl === "failed") acts += '<button class="btn btn-outline btn-sm" data-act="gpu-dl">重试自动下载</button>';
    acts += '<button class="btn btn-outline btn-sm" data-act="gpu-manual">' +
      (manualShown() ? "收起手动步骤" : "手动下载安装") + "</button>" +
      '<button class="btn btn-quiet btn-sm" data-act="gpu-recheck">重新检测</button>';
    return '<div class="gpu-dl warn"><b>' + d.title + "</b>" +
      "<p>" + d.why + '</p><p class="t-caption">' + d.tip + "</p>" +
      '<div class="kv-row" style="margin-top:10px">' + acts + "</div>" +
      (manualShown() ? gpuManualSteps() : "") + "</div>";
  }

  function deviceStrip() {
    var g = D.GPU[state.gpu];
    var t = state.trans;
    var lack = needModel();
    var chips = lack ? '<span class="chip warn">模型未下载</span>' : "";
    if (state.gpu === "missing") {
      chips += '<span class="chip warn">缺 ' + g.missing.map(function (m) { return m.name; }).join("、") + "</span>";
    }
    if (state.gpu === "fail") chips += '<span class="chip warn">检测未完成</span>';
    var head = '<div class="device"><span class="tone" data-tone="' + g.tone + '"></span>' +
      "<span>本次使用：<b>" + g.label + "</b></span>" +
      '<span class="t-caption">' + engineLabel(t.engine) + " · " + t.size + "</span>" + chips +
      '<span class="why"><button class="btn btn-quiet btn-sm" data-act="device-toggle" aria-expanded="' + state.deviceOpen + '">' +
      (state.deviceOpen ? "收起" : "为什么") + "</button></span></div>";
    if (!state.deviceOpen) return head;
    /* 生成页只给结论与影响：下载、手动安装、重新检测都在设置页与引导页，不在这里堆操作 */
    return head + '<div class="device-body"><p>' + g.reason + "</p>" +
      '<div class="kv">' + g.detail.map(function (x) { return '<span class="t-caption">' + x + "</span>"; }).join("") + "</div>" +
      '<p class="t-caption">转写引擎：' + engineName(t.engine) + "（" + (engineLocal(t.engine) ? "本地" : "在线") + "）· 档位 " + t.size +
      " · 设备 " + t.device + " · 语言 " + t.lang + "</p>" +
      (lack ? '<p class="t-caption">「' + t.size + "」还没下载：本地转写暂时跑不了。</p>" : "") +
      gpuBody(g) +
      '<div class="kv-row" style="margin-top:12px">' +
      (lack ? '<a class="link-quiet t-caption" data-act="go-set" data-cat="trans" data-item="tiers">到「音频转写配置 → 模型档位」下载或手动安装</a>' : "") +
      (state.gpu === "missing" || state.gpu === "fail"
        ? '<a class="link-quiet t-caption" data-act="go-set" data-cat="trans" data-item="gpu">到「音频转写配置 → GPU 运行库」处理</a>' : "") +
      '<a class="link-quiet t-caption" data-act="ob-open">重新打开设置引导</a></div></div>';
  }

  /* 还没配的必需项：生成页一行提示 + 设置页顶部一条，不做大卡片 */
  function todoItems() {
    var d = obDone(), out = [];
    if (!d.model) out.push("模型 API");
    if (!d.trans) out.push("转写模型");
    if (!d.gpu) out.push("GPU 运行库");
    return out;
  }
  function todoLine(inSettings) {
    var items = todoItems();
    if (!items.length || state.todoClosed) return "";
    return '<div class="todo-line"><span>还没配：' + items.join("、") + "</span>" +
      '<a class="link-quiet t-caption" data-act="ob-open">打开设置引导</a>' +
      (inSettings ? "" : '<a class="link-quiet t-caption" data-act="go-set" data-cat="model">去设置</a>') +
      '<button class="x" data-act="todo-close" aria-label="不再提示">×</button></div>';
  }

  /* ---------------- 0 · 首次打开引导页 ---------------- */
  function provById(id) {
    for (var i = 0; i < D.PROVIDERS.length; i++) if (D.PROVIDERS[i].id === id) return D.PROVIDERS[i];
    return null;
  }
  function tierSize(v) {
    for (var i = 0; i < D.WHISPER_TIERS.length; i++) if (D.WHISPER_TIERS[i].v === v) return D.WHISPER_TIERS[i].size;
    return "";
  }
  function obDone() {
    var o = state.ob;
    return {
      model: (o.prov === "ollama" || !!o.key) && !!o.model,
      trans: !engineLocal(state.trans.engine) || !needModel(),
      gpu: state.gpu === "ok" || state.gpu === "none"
    };
  }
  function obModel() {
    var o = state.ob, m = D.ONBOARD.model, p = provById(o.prov) || D.PROVIDERS[0];
    var chips = m.provs.map(function (id) {
      var x = provById(id);
      if (!x) return "";
      return '<button class="choice" data-act="ob-prov" data-v="' + id + '" aria-pressed="' + (o.prov === id) + '">' +
        '<span class="nm">' + esc(x.nm) + '</span><span class="ds">' + x.type + (x.enabled ? " · 已启用" : "") + "</span></button>";
    }).join("");
    var tr = o.tested;
    return '<div class="ob-card"><h2>' + m.head + '</h2><p class="t-caption">' + m.sub + "</p>" +
      '<div class="sub-head">选一个供应商</div><div class="choice-grid three">' + chips + "</div>" +
      '<div class="form-grid" style="margin-top:16px">' +
      '<div class="field"><label>' + m.baseLabel + '</label><input id="obBase" type="text" value="' + esc(o.base || p.base) + '" aria-label="' + m.baseLabel + '"></div>' +
      '<div class="field"><label>' + m.keyLabel + '</label><input id="obKey" type="password" value="' + esc(o.key) + '" placeholder="' +
      (o.prov === "ollama" ? "本地模型不需要" : m.keyPh) + '" aria-label="' + m.keyLabel + '"></div>' +
      '<div class="field"><label>' + m.modelLabel + '</label><input id="obModel" type="text" value="' + esc(o.model) + '" placeholder="' + m.modelPh + '" aria-label="' + m.modelLabel + '"></div>' +
      "</div>" +
      '<div class="kv-row" style="margin-top:14px"><button class="btn btn-outline btn-sm" data-act="ob-test">' + m.test + "</button>" +
      '<span class="t-caption">' + m.testHint + "</span></div>" +
      (tr ? '<div class="notice ' + (tr.ok ? "info" : "warn") + '" style="margin-top:10px"><span>' + esc(tr.text) + "</span></div>" : "") +
      '<div class="sub-head">密钥怎么存</div>' + notes(m.security) + "</div>";
  }
  function obTrans() {
    var t = D.ONBOARD.trans, st = state.trans;
    var local = engineLocal(st.engine);
    var ts = tierState(st.size);
    var ready = !local || (ts && ts.state === "ready");
    var h = '<div class="ob-card"><h2>' + t.head + '</h2><p class="t-caption">' + t.sub + "</p>" +
      '<div class="form-grid" style="margin-top:16px">' +
      '<div class="field"><label>转写引擎</label><select id="trEngine" aria-label="转写引擎">' +
      D.ENGINES.map(function (e) {
        return '<option value="' + e.v + '"' + (st.engine === e.v ? " selected" : "") + ">" + e.label + "</option>";
      }).join("") + "</select></div>" +
      '<div class="field"><label>模型档位</label><select id="trSize" aria-label="模型档位"' + (local ? "" : " disabled") + ">" +
      tierOptions().map(function (o) {
        return '<option value="' + o.v + '"' + (st.size === o.v ? " selected" : "") + ">" + o.label + "</option>";
      }).join("") + "</select></div></div>";
    if (!local) {
      h += '<div class="notice info" style="margin-top:14px"><span>在线引擎不用下载模型；<b>音频会上传到对方服务器</b>，介意就换回本地引擎。</span></div>';
    } else if (ready) {
      h += '<div class="notice info" style="margin-top:14px"><span>「' + st.size + "」已就绪，可以直接用。</span></div>";
    } else {
      h += '<div class="notice warn" style="margin-top:14px"><span>「' + st.size + "」还没下载（" + tierSize(st.size) + "）。</span></div>" +
        '<div class="kv-row" style="margin-top:12px">' +
        (ts && ts.state === "downloading"
          ? '<button class="btn btn-solid" disabled>下载中…</button>'
          : '<button class="btn btn-solid" data-act="tier-dl" data-v="' + st.size + '">开始下载 ' + st.size + "</button>") +
        '<button class="btn btn-outline" data-act="ob-manual">' + (state.obManual ? "收起手把手" : t.manualToggle) + "</button></div>" +
        '<p class="t-caption">' + t.autoNote + "</p>" +
        (state.obManual ? modelManualSteps() : "");
    }
    /* 换档位 / 换引擎始终可选：已就绪时也保留，避免想换时找不到入口 */
    h += '<div class="sub-head">' + (ready ? "想换别的" : "不想下这个档位") + "</div>" +
      '<div class="kv-row">' + t.alts.map(function (a, i) {
        return '<button class="btn btn-outline btn-sm" data-act="' + (i === 0 ? "ob-size-base" : "ob-engine-online") + '">' + a.k + "</button>";
      }).join("") + "</div>" +
      '<p class="t-caption">' + t.alts.map(function (a) { return a.k + "：" + a.d; }).join("；") + "。</p>";
    return h + "</div>";
  }
  function obGpu() {
    var g = D.GPU[state.gpu], G = D.ONBOARD.gpu;
    var h = '<div class="ob-card"><h2>' + G.head + '</h2><p class="t-caption">' + G.sub + "</p>" +
      '<div class="notice ' + (state.gpu === "ok" || state.gpu === "none" ? "info" : "warn") + '" style="margin-top:14px"><span>' + g.reason + "</span></div>" +
      gpuBody(g);
    if (state.gpu === "none") h += '<p class="t-caption">' + G.noneNote + "</p>";
    if (state.gpu === "ok") h += '<p class="t-caption">' + G.okNote + "</p>";
    if (state.gpu === "missing") h += gpuDownloadBox();
    h += '<div class="kv-row" style="margin-top:14px">' +
      (state.gpuDl ? "" : '<button class="btn btn-outline btn-sm" data-act="gpu-recheck">重新检测</button>') +
      gpuFixActions() + "</div>";
    if (state.gpu === "missing" && manualShown() && !state.gpuDl) h += gpuManualSteps();
    return h + "</div>";
  }
  function obFinish() {
    var d = obDone();
    var rows = [["模型 API", d.model, "model"], ["转写模型", d.trans, "trans"], ["GPU 加速", d.gpu, "gpu"]];
    return '<div class="ob-card"><h2>配置结果</h2><p class="t-caption">没配完的项随时可以在「设置」里补。</p>' +
      '<table class="rec-table" style="margin-top:14px"><thead><tr><th>项目</th><th>状态</th><th></th></tr></thead><tbody>' +
      rows.map(function (r) {
        var cat = r[2] === "model" ? "model" : "trans";
        var item = r[2] === "gpu" ? "gpu" : r[2] === "trans" ? "tiers" : "";
        return "<tr><td>" + r[0] + '</td><td><span class="chip ' + (r[1] ? "ok" : "warn") + '">' + (r[1] ? "已就绪" : "还没配") + "</span></td>" +
          (r[1] ? "<td></td>" : '<td><a class="link-quiet t-caption" data-act="go-set" data-cat="' + cat + '" data-item="' + item + '">去设置</a></td>') + "</tr>";
      }).join("") + "</tbody></table></div>";
  }
  function pageOnboard() {
    var o = state.ob, d = D.ONBOARD, done = obDone();
    var rail = d.steps.map(function (s, i) {
      var n = i + 1;
      var st = o.step === n ? "now" : (done[s.id] ? "done" : "wait");
      return '<button class="ob-step" data-act="ob-step" data-v="' + n + '" data-s="' + st + '" aria-current="' + (o.step === n) + '">' +
        '<span class="n">' + n + '</span><span class="nm">' + s.nm + '</span><span class="ds">' + s.ds + "</span></button>";
    }).join("");
    var body = o.step === 1 ? obModel() : o.step === 2 ? obTrans() : o.step === 3 ? obGpu() : obFinish();
    return '<div class="ob-wrap"><div class="ob-head"><p class="eyebrow">首次打开 · 设置引导</p>' +
      "<h1>" + d.title + '</h1><p class="gen-sub">' + d.sub + "</p></div>" +
      '<div class="ob-rail">' + rail + "</div>" + body +
      '<div class="ob-foot"><a class="link-quiet t-caption" data-act="ob-skip">' + d.skip + "</a>" +
      '<span class="t-caption">' + d.skipNote + "</span>" +
      '<div class="acts">' + (o.step > 1 ? '<button class="btn btn-outline" data-act="ob-prev">上一步</button>' : "") +
      (o.step < 4 ? '<button class="btn btn-solid" data-act="ob-next">下一步</button>'
        : '<button class="btn btn-solid" data-act="ob-finish">' + d.finish + "</button>") + "</div></div></div>";
  }

  function genInput() {
    var busy = state.taskState === "running" || state.taskState === "stalled";
    var lack = needModel();
    /* 全页只有这一个实心按钮（引导已移到独立的设置引导页，不再抢实心） */
    var h = '<div class="paper-input">' +
      '<select id="platform" aria-label="平台">' + D.PLATFORMS.map(function (p) {
        return "<option" + (p === state.platform ? " selected" : "") + ">" + p + "</option>";
      }).join("") + "</select>" +
      '<span class="vline"></span>' +
      '<input id="url" aria-label="链接" placeholder="粘贴视频、图文、播客链接，或整段分享文案" value="' + esc(state.genUrl) + '">' +
      '<button class="btn btn-solid" data-act="start"' + (busy ? " disabled" : "") + ">" +
      (busy ? "正在读…" : lack ? "先配置转写" : "开始读") + "</button></div>";
    if (state.genUpload) {
      h += '<div class="upload"><span>已选择本地文件：<b>' + esc(state.genUpload) + "</b></span>" +
        '<span class="t-caption">上传完成后自动填入链接栏</span>' +
        '<button class="btn btn-outline btn-sm" data-act="clear-upload">移除</button></div>';
    }
    h += '<p class="support">支持 B 站 / YouTube / 抖音 / 快手 / 小红书 / 小宇宙播客 / 本地音视频</p>';
    if (state.genHint) h += '<div class="notice info"><span>' + state.genHint + "</span></div>";
    if (state.genMismatch) {
      h += '<div class="notice warn"><span>链接看起来是「' + state.genMismatch + '」的内容，当前选的是「' + state.platform + '」。</span>' +
        '<button class="btn btn-outline btn-sm" data-act="fix-platform">更正为「' + state.genMismatch + '」</button></div>';
    }
    return h;
  }

  function dufaPills() {
    var d = state.dufa;
    var type = D.STYLE_TYPES.filter(function (t) { return t.v === d.type; })[0];
    var fmts = D.FORMATS.filter(function (f) { return d.formats[f.v]; }).map(function (f) { return f.label; });
    var mo = modelOptions().filter(function (m) { return m.v === d.model; })[0];
    /* 读法一行：风格、模型、格式三个胶囊 + 「改」；深度与转写策略在抽屉里 */
    return '<div class="dufa-row">' +
      '<span class="pill" data-act="dufa">风格 <b>' + type.label + "</b></span>" +
      '<span class="pill" data-act="dufa">模型 <b>' + (mo ? mo.v : d.model) + "</b></span>" +
      '<span class="pill" data-act="dufa">格式 <b>' + (fmts.length ? fmts.join(" + ") : "仅正文") + "</b></span>" +
      '<button class="btn btn-quiet" data-act="dufa">改</button></div>';
  }

  function taskCard() {
    if (state.taskState === "idle") {
      return '<div class="idle-card"><p class="t-read">现在没有在读的内容。</p>' +
        '<p class="t-caption">粘贴链接，或在「平台」里选「本地文件」上传音视频，就能开始。笔记和原文会分开保存，转写默认不露脸。</p></div>';
    }
    var t = curTask();
    var steps = D.STAGES.map(function (s, i) {
      var st = i < t.stage ? "done" : i === t.stage ? "now" : "wait";
      if (t.state === "done") st = "done";
      return '<span class="task-step" data-state="' + st + '"><span class="dot"></span>' + s + "</span>";
    }).join("");
    var head = '<div class="task-top"><span class="task-now">' + t.now + "</span>" +
      '<span class="t-meta num">' + (t.state === "done" ? t.elapsed : "<b>" + t.progress + "%</b> · " + t.detail) + "</span></div>";

    if (state.taskState === "failed") return failCard(false);

    var body = '<div class="task-card" id="taskCard"><span class="zhu-track"></span>' +
      '<span class="zhu" id="taskFill" style="height:0px"></span>' + head +
      '<div class="task-steps">' + steps + "</div>";

    if (state.taskState === "stalled") {
      body += '<div class="stall"><p><b>疑似卡在「' + D.STAGES[t.stage] + '」阶段</b>：' + t.detail + "。</p>" +
        '<p class="t-caption" style="margin-top:6px">可能仍在慢慢处理，也可能是网络或模型接口卡住了。</p>' +
        '<div class="acts"><button class="btn btn-quiet btn-sm" data-act="stall-wait">继续等</button>' +
        '<button class="btn btn-outline btn-sm" data-act="stall-cpu">用 CPU 继续</button>' +
        '<button class="btn btn-quiet btn-sm" data-act="stall-restart">从头重来</button></div></div>';
    }
    if (t.stream) {
      body += '<div class="stream"><div class="hd"><span class="dot breathe" style="width:5px;height:5px;border-radius:99px;background:var(--accent)"></span>笔记正在生成，实时预览</div>' +
        '<div class="bd">' + esc(t.stream) + "</div></div>";
    }
    body += '<div class="log"><button class="hd" data-act="log-toggle" aria-expanded="' + state.logOpen + '">' +
      "<span>执行日志（" + t.log.length + "）</span><span>" + (state.logOpen ? "收起" : "展开") + "</span></button>" +
      (state.logOpen ? '<div class="bd">' + t.log.map(function (l) { return "<div>" + l + "</div>"; }).join("") + "</div>" : "") + "</div>";

    body += '<div class="task-foot">' +
      (state.taskState === "done"
        ? '<button class="btn btn-outline btn-sm" data-go="read" data-id="ep4">查看笔记</button>'
        : '<span class="t-caption">进度只在左侧朱线上；任务列表在顶部状态条里</span>') +
      '<a class="link-quiet t-caption" data-act="open-tasks">打开任务</a></div></div>';
    return body;
  }

  function failCard(solid) {
    var f = D.FAILURES[state.failKey];
    var kept = f.kept.length
      ? '<div class="kept">' + f.kept.map(function (k) { return '<span class="chip ok">✓ ' + k + "</span>"; }).join("") + "</div>"
      : '<p class="t-meta">' + f.keptNote + "</p>";
    return '<div class="fail-card"><span class="zhu-track"></span>' +
      "<h2>" + f.title + "</h2>" +
      '<p class="t-caption" style="margin-top:8px">卡在「' + f.stage + '」阶段 · <span class="code">' + f.code + "</span></p>" +
      '<div class="fail-grid">' +
      '<div class="fail-sec"><div class="lb">卡在哪一步</div><p>「' + f.stage + '」阶段</p></div>' +
      '<div class="fail-sec"><div class="lb">发生了什么</div><p>' + f.what + "</p></div>" +
      '<div class="fail-sec"><div class="lb">为什么</div><p>' + f.why + "</p></div>" +
      '<div class="fail-sec"><div class="lb">已经保留了什么</div>' + kept + "</div>" +
      "</div>" +
      '<div class="fail-hint">建议：' + f.hint + "</div>" +
      '<div class="fail-actions"><button class="btn ' + (solid ? "btn-solid" : "btn-outline") + '" data-act="fail-primary">' + f.primary + "</button>" +
      '<button class="btn btn-quiet" data-act="fail-secondary">' + f.secondary + "</button>" +
      '<a class="link-quiet t-caption" data-act="log-toggle">展开日志</a></div></div>';
  }

  function recentGrid() {
    return '<div class="recent-grid">' + D.LIB.slice(0, 4).map(function (it) {
      return '<a class="recent-card" href="#read" data-go="read" data-id="' + it.id + '">' + thumb(it) +
        '<div class="recent-body"><div class="tt">' + it.t + "</div>" +
        '<div class="st num">' + cardStat(it) + "</div>" + tagRow(it) + "</div></a>";
    }).join("") + "</div>";
  }

  function histTools() {
    return '<div class="hist-tools"><div class="search"><span class="t-caption">⌕</span>' +
      '<input id="histInput" placeholder="搜标题…" value="' + esc(state.histQuery) + '" aria-label="搜索任务"></div>' +
      '<div class="seg" aria-label="按状态筛选">' +
      [["all", "全部"], ["open", "未完成"], ["failed", "失败"], ["done", "已完成"]].map(function (f) {
        return '<button data-act="hist-filter" data-v="' + f[0] + '" aria-pressed="' + (state.histFilter === f[0]) + '">' + f[1] + "</button>";
      }).join("") + "</div>" +
      '<span class="t-caption" style="margin-left:auto">任务不进笔记库</span></div>';
  }
  function histRows() {
    var q = state.histQuery.trim().toLowerCase();
    var list = HIST.filter(function (h) {
      var open = h.state === "queued" || h.state === "running" || h.state === "stalled";
      if (state.histFilter === "open" && !open) return false;
      if (state.histFilter === "failed" && h.state !== "failed") return false;
      if (state.histFilter === "done" && h.state !== "done") return false;
      if (!q) return true;
      return (h.title + " " + h.platform).toLowerCase().indexOf(q) >= 0;
    });
    if (!list.length) {
      return '<div class="empty" style="padding:32px 0"><p class="t-meta">没有匹配的任务。</p>' +
        '<button class="btn btn-outline btn-sm" data-act="hist-reset">清除搜索</button></div>';
    }
    return '<div class="hist-list">' + list.map(function (h) {
      var open = h.state === "queued" || h.state === "running" || h.state === "stalled";
      var retry = h.state === "failed"
        ? '<button class="btn btn-quiet btn-sm" data-act="hist-retry">重试</button>' : "";
      return '<div class="task-row"><div class="tr-top">' +
        '<span class="t">' + esc(h.title) + "</span>" +
        '<span class="chip ' + STATE_CHIP[h.state] + '">' + STATE_LABEL[h.state] +
        (h.state === "running" || h.state === "stalled" ? " " + h.progress + "%" : "") + "</span>" +
        retry +
        '<button class="menu" data-act="hist-menu" data-id="' + h.id + '" aria-label="更多操作">···</button></div>' +
        '<div class="tr-meta"><span>' + h.platform + " · " + h.dur + "</span>" +
        "<span>" + h.when + " · " + h.ver + " 个版本</span></div>" +
        (open ? '<div class="tr-now">' + esc(h.now || "") + "</div>" + stageTrack(h) : "") +
        "</div>";
    }).join("") + "</div>";
  }
  function openTasks() {
    openSheet(sheetHead("任务", "排队、进行中、卡住、失败、已完成都在这里；任务不进笔记库") +
      histTools() + histRows() +
      '<p class="t-caption" style="margin-top:18px">失败任务可以只重试失败的那一步，已保留的产物会复用。</p>' +
      '<p class="t-caption" style="margin-top:6px">状态只认服务端一份（<code>/api/tasks</code>），本地只做缓存：任务条、这个抽屉与收件箱永远一致。' +
      "后端不可用时这里显示缓存快照，顶部会有降级提示。</p>");
  }

  function pageGen() {
    return '<div class="gen-wrap">' +
      '<p class="eyebrow">' + EP.dur + " → " + fmt(EP.chars) + " 字 · 原文 " + EP.srcParas + " 段</p>" +
      '<h1 class="gen-lede">链接放这儿，笔记随后就到。</h1>' +
      '<p class="gen-sub">书童把音视频读成两份文本：笔记，和去口水的书面原文。转写只在需要核对时才露脸。</p>' +
      deviceStrip() + todoLine(false) + genInput() + dufaPills() +
      '<div class="section-head"><h2>正在整理</h2><span class="t-micro">状态与成果分开：任务不进笔记库</span></div>' +
      taskCard() +
      '<div class="section-head"><h2>最近整理完的</h2><span class="t-micro">按整理完的时间排</span></div>' +
      recentGrid() +
      '<div class="recent-foot"><a class="link-quiet t-meta" data-go="lib">全部 ' + D.LIB.length + " 篇 →</a></div>" +
      "</div>";
  }

  /* ---------------- 2 · 阅读页 ---------------- */
  /* 窄屏判定：评审开关或真实视口 ≤900px */
  function narrowNow() {
    return state.narrow || !!(window.matchMedia && window.matchMedia("(max-width:900px)").matches);
  }
  function readHead() {
    var doc = curDoc(), v = D.VERSIONS[state.verIdx];
    /* 窄屏：原文收成右侧 30px 竖标签，点开抽屉；对照要两栏，窄屏不提供 */
    var modes = narrowNow() ? [["note", "笔记"]] : [["note", "笔记"], ["src", "原文"], ["compare", "对照"]];
    var effMode = narrowNow() && (state.mode === "src" || state.mode === "compare") ? "note" : state.mode;
    var srcOk = srcAvailable();
    return '<div class="rd-head"><div class="rd-top"><div>' +
      '<a class="t-caption link-quiet" data-go="lib">← 笔记库</a>' +
      "<h1>" + esc(doc.t) + "</h1>" +
      '<div class="rd-meta"><span>' + doc.platform + '</span><span class="num">' + doc.dur + "</span>" +
      '<span class="num">' + fmt(doc.chars) + " 字</span><span>原文 " + EP.srcParas + " 段</span>" +
      "<span>" + doc.type + " · " + doc.depth + "</span><span>" + v.model + "</span><span>生成于 " + v.at + "</span></div>" +
      "</div>" +
      '<div><label class="t-micro" for="verSel">版本</label><br>' +
      '<select class="sel" id="verSel" aria-label="选择版本">' + D.VERSIONS.map(function (x, i) {
        return '<option value="' + i + '"' + (i === state.verIdx ? " selected" : "") + ">" + x.label + " · " + x.at + "</option>";
      }).join("") + "</select></div></div>" +
      '<div class="rd-actions">' +
      '<div class="seg" role="group" aria-label="阅读模式">' + modes.map(function (m) {
        var off = m[0] === "compare" && !srcOk;
        return '<button data-act="mode" data-v="' + m[0] + '" aria-pressed="' + (effMode === m[0] && !state.mindmap) + '"' +
          (off ? ' aria-disabled="true" title="原文未整理完成，对照不可用"' : "") + ">" + m[1] + "</button>";
      }).join("") + "</div>" +
      '<button class="btn btn-outline btn-sm" data-act="mindmap" aria-pressed="' + state.mindmap + '">导图</button>' +
      '<button class="btn btn-outline btn-sm" data-act="copy">复制</button>' +
      '<div class="export-menu"><button class="btn btn-outline btn-sm" data-act="export">导出</button>' +
      '<div class="export-pop" data-pop="export" data-open="' + state.exportOpen + '">' +
      '<button data-act="export-note">导出笔记</button>' +
      '<button data-act="export-src">导出原文</button>' +
      '<div class="sep"></div>' +
      '<button data-act="export-vault">加入知识库</button>' +
      '<button data-act="export-dir">结果目录</button></div></div>' +
      '<div class="export-menu"><button class="btn btn-outline btn-sm" data-act="more">更多</button>' +
      '<div class="export-pop" data-pop="more" data-open="' + state.moreOpen + '">' +
      '<button data-act="toc-sheet">目录</button>' +
      '<button data-act="open-transcript">查看转写</button>' +
      '<button data-act="open-chat">问答</button></div></div>' +
      "</div>" +
      (state.doneBar ? doneBar() : "") +
      "</div>" +
      srcTab();
  }
  function srcTab() {
    return '<button class="src-tab" data-act="src-sheet" aria-label="打开原文 · ' + EP.srcParas +
      ' 段" title="原文 · ' + EP.srcParas + ' 段"><span>原文</span></button>';
  }
  /* 窄屏原文抽屉：不带朱线，避免与正文那条朱线重复 */
  function openSrcSheet() {
    var inner;
    if (state.srcOverride === "skipped") {
      var r = D.SRC_SKIP[state.srcSkip];
      inner = '<p class="read-label">原文 · 未生成</p>' +
        '<div class="notice info"><span><b>' + r.label + "。</b>" + r.text + "</span></div>";
    } else if (!srcAvailable()) {
      var f = state.srcOverride === "failed";
      inner = '<p class="read-label">' + (f ? "原文 · 没有整理成功" : "原文 · 部分兜底 · 3 块未达标") + "</p>" +
        srcNotice() + (f ? "" : srcParas("", true));
    } else {
      inner = '<p class="read-label">' + srcLabel() + "</p>" + srcParas("", false);
    }
    openSheet(sheetHead("原文", "窄屏下原文收在抽屉里；与笔记是同一份书面稿") + inner +
      '<div class="rail-foot"><span class="t-caption">转写默认不露脸</span>' +
      '<a class="link-quiet t-caption" data-act="open-transcript">查看转写 · ' + EP.trSegs + " 段</a></div>");
  }
  function doneBar() {
    return '<div class="done-bar"><span>笔记已生成 · 用时 3 分 08 秒</span>' +
      '<span class="acts"><button class="btn btn-outline btn-sm" data-act="export-dir">结果目录</button>' +
      '<button class="btn btn-outline btn-sm" data-act="export-vault">加入知识库</button>' +
      '<button class="btn btn-outline btn-sm" data-act="again">再来一条</button></span></div>';
  }
  function verNote() {
    var v = D.VERSIONS[state.verIdx];
    if (state.verIdx === 0) return "";
    return '<div class="ver-note">' + v.label + "（" + v.at + " · " + v.model + " · " + v.depth + "）：" + v.diff + "</div>";
  }
  function placeholderBody(doc) {
    return '<div class="page-read"><div class="read-single">' + zhuFill() +
      '<p class="read-label">笔记 · 书童整理 · ' + fmt(doc.chars) + " 字</p>" +
      '<div class="note-body" id="noteBody"><p>' + esc(doc.lead) + "</p>" +
      '<p class="t-meta">演示稿只为第 01 篇提供完整笔记、原文与转写；其余条目用于验证列表、筛选、排序与批量操作。</p></div>' +
      '<div class="rail-foot"><span class="t-caption">转写默认不露脸</span>' +
      '<span class="t-caption">需要核对时到「更多 → 查看转写」</span></div></div></div>';
  }
  function notePane() {
    var doc = curDoc();
    return '<div class="read-single">' + zhuFill() + '<p class="read-label">' + noteLabel() + "</p>" +
      verNote() + '<div class="note-body" id="noteBody">' + noteBody() + "</div>" +
      (doc.id === "ep1" ? measureBar(doc) : "") +
      '<div class="rail-foot"><span class="t-caption">转写默认不露脸</span>' +
      '<span class="t-caption">需要核对时到「更多 → 查看转写」</span></div></div>';
  }
  function srcPane(inCompare) {
    if (state.srcOverride === "skipped") {
      var r = D.SRC_SKIP[state.srcSkip];
      return '<div class="read-single">' + zhuFill() +
        '<p class="read-label">原文 · 未生成</p>' +
        '<div class="notice info"><span><b>' + r.label + "。</b>" + r.text + "</span>" +
        '<button class="btn btn-outline btn-sm" data-act="open-transcript">查看转写</button></div>' +
        '<div class="rail-foot"><span class="t-caption">笔记不受影响，原文可以单独重跑</span>' +
        '<span class="t-caption">跳过原因共四种：功能关闭 / 图文不需要 / 转写太短 / 转写超上限</span></div></div>';
    }
    if (!srcAvailable()) {
      var f = state.srcOverride === "failed";
      var inner = '<p class="read-label">' + (f ? "原文 · 没有整理成功" : "原文 · 部分兜底 · 3 块未达标") + "</p>" +
        srcNotice() + (f ? "" : srcParas("srcBody", true)) +
        '<div class="rail-foot"><span class="t-caption">' + (f ? "转写已保存" : "兜底段落标为原始转写 · 未校对") + "</span>" +
        '<a class="link-quiet t-caption" data-act="open-transcript">查看转写 · ' + EP.trSegs + " 段</a></div>";
      return '<div class="read-single">' + zhuFill() + inner + "</div>";
    }
    var inner2 = '<p class="read-label">' + srcLabel() + "</p>" + srcParas(inCompare ? "" : "srcBody") +
      '<div class="rail-foot"><span class="t-caption">' + (inCompare ? "与左侧笔记逐段对应" : "转写默认不露脸") + "</span>" +
      '<a class="link-quiet t-caption" data-act="open-transcript">查看转写 · ' + EP.trSegs + " 段</a></div>";
    if (inCompare) return '<div class="cmp-src">' + inner2 + "</div>";
    return '<div class="read-single">' + zhuFill() + inner2 + "</div>";
  }
  function mindmapPane() {
    var branches = D.SECTIONS.map(function (s) { return [s.title, s.html.replace(/<[^>]+>/g, "").slice(0, 46) + "…"]; });
    return '<div class="page-read"><div class="read-single" style="padding-left:0"><div class="mindmap">' +
      '<div class="root">' + esc(curDoc().t) + "</div>" +
      branches.map(function (b) { return '<div class="branch"><b>' + b[0] + "</b><span>" + b[1] + "</span></div>"; }).join("") +
      "</div></div></div>";
  }
  function failPage() {
    return '<div class="page-read"><div class="read-fail">' + failCard(true) + "</div></div>";
  }
  function pageRead() {
    var doc = curDoc();
    var head = readHead();
    if (state.mode === "fail") return head + failPage();
    if (state.mindmap) return head + mindmapPane();
    if (doc.id !== "ep1") return head + placeholderBody(doc);
    /* 窄屏不提供原文 / 对照两态：原文走右侧竖标签抽屉 */
    var mode = narrowNow() && (state.mode === "src" || state.mode === "compare") ? "note" : state.mode;
    if (mode === "compare") {
      if (!srcAvailable()) {
        return head + '<div class="page-read">' + notePane() + srcNotice() + "</div>";
      }
      return head + '<div class="page-read"><div class="read-compare"><div class="cmp-note">' +
        zhuFill() + '<p class="read-label">' + noteLabel() + "</p>" +
        '<div class="note-body" id="noteBody">' + noteBody() + "</div></div>" + srcPane(true) + "</div></div>";
    }
    if (mode === "src") return head + '<div class="page-read">' + srcPane(false) + "</div>";
    return head + '<div class="page-read">' + notePane() + "</div>";
  }

  /* ---------------- 3 · 笔记库 ---------------- */
  function libFiltered() {
    var kw = state.keyword.trim().toLowerCase();
    var list = D.LIB.filter(function (it) {
      if (state.filter === "unread" && !it.unread) return false;
      if (state.filter === "src" && !it.src) return false;
      if (state.filter === "srcfail" && it.srcState !== "failed") return false;
      if (state.filter === "fav" && !it.fav) return false;
      if (state.lplatform !== "all" && it.platform !== state.lplatform) return false;
      if (state.ltype !== "all" && it.type !== state.ltype) return false;
      if (state.ldepth !== "all" && it.depth !== state.ldepth) return false;
      if (state.lrange !== "all") {
        var lim = state.lrange === "today" ? 0 : state.lrange === "7d" ? 7 : 30;
        if ((it.daysAgo == null ? 999 : it.daysAgo) > lim) return false;
      }
      if (state.ltag !== "all" && it.tags.indexOf(state.ltag) < 0) return false;
      if (state.lcol !== "all" && it.collection !== state.lcol) return false;
      if (!kw) return true;
      return (it.t + " " + it.lead + " " + it.platform + " " + it.tags.join(" ")).toLowerCase().indexOf(kw) >= 0;
    });
    if (state.sort === "long") list = list.slice().sort(function (a, b) { return b.durSec - a.durSec; });
    if (state.sort === "short") list = list.slice().sort(function (a, b) { return a.durSec - b.durSec; });
    if (state.sort === "old") list = list.slice().reverse();
    return list;
  }
  function srcChip(it) {
    if (it.srcState === "ok" || it.srcState === "none") return "";
    return '<span class="chip ' + SRC_CHIP[it.srcState] + '">' + SRC_LABEL[it.srcState] + "</span>";
  }
  /* 无原文的条目写明原因，不只写「无原文」 */
  function srcText(it) {
    if (it.srcState === "none" && it.srcWhy) return "无原文 · " + D.SRC_SKIP[it.srcWhy].label;
    return SRC_LABEL[it.srcState];
  }
  function colChip(it) {
    return it.collection ? '<span class="chip info">合集 · ' + it.collection + "</span>" : "";
  }
  function libCard(it) {
    var sel = state.batch && state.selected[it.id];
    var last = it.last > 0 && !state.batch;
    return '<div class="lib-card" data-go="read" data-id="' + it.id + '">' +
      (last ? '<span class="zhu-tick"></span>' : "") +
      (state.batch ? '<span class="check" data-act="select" data-id="' + it.id + '" aria-checked="' + !!sel + '" role="checkbox"></span>' : "") +
      thumb(it) +
      '<div class="recent-body"><div class="tt">' + it.t + "</div>" +
      '<div class="st num">' + cardStat(it) + "</div>" + tagRow(it) + colChip(it) + srcChip(it) +
      '<div class="last">' + (it.last ? "上次读到 " + it.last + "%" : it.d) +
      " · " + srcText(it) + "</div></div></div>";
  }
  function libRow(it) {
    var sel = state.batch && state.selected[it.id];
    var last = it.last > 0 && !state.batch;
    return '<div class="lib-row" data-go="read" data-id="' + it.id + '">' +
      (last ? '<span class="zhu-tick"></span>' : "") +
      (state.batch ? '<span class="check" data-act="select" data-id="' + it.id + '" aria-checked="' + !!sel + '" role="checkbox"></span>' : "") +
      '<span class="k">' + it.idx + "</span>" +
      '<span class="t">' + it.t + '<span class="s" style="display:block">' + it.lead + "</span></span>" +
      '<span class="s num">' + cardStat(it) + "</span>" +
      '<span class="s">' + it.platform + " · " + it.d + " · " + srcText(it) +
      (it.collection ? " · " + it.collection : "") + "</span>" +
      '<button class="icon-btn" data-act="fav" data-id="' + it.id + '" aria-label="收藏" title="收藏">' +
      (it.fav ? "★" : "☆") + "</button></div>";
  }
  function libEmpty(hasFilters) {
    return '<div class="empty"><svg viewBox="0 0 120 120"><rect x="18" y="26" width="84" height="68" rx="2"/>' +
      '<path d="M18 44h84M34 26v68M52 58h40M52 70h28M52 82h34"/></svg>' +
      (hasFilters
        ? '<p class="t-read">没有符合条件的笔记。</p><button class="btn btn-outline" data-act="lib-clear">清除筛选</button>'
        : '<p class="t-read">还没有笔记。0 篇。</p><button class="btn btn-outline" data-go="gen">去生成一篇</button>') +
      "</div>";
  }
  function pageLib() {
    var all = libFiltered();
    var total = all.length;
    var pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
    if (state.lpage > pages) state.lpage = pages;
    var slice = all.slice((state.lpage - 1) * PAGE_SIZE, state.lpage * PAGE_SIZE);
    var hasFilters = state.keyword.trim() || state.filter !== "all" || state.lplatform !== "all" ||
      state.ltype !== "all" || state.ldepth !== "all" || state.lrange !== "all" ||
      state.ltag !== "all" || state.lcol !== "all";
    var selCount = Object.keys(state.selected).filter(function (k) { return state.selected[k]; }).length;
    var totalChars = D.LIB.reduce(function (s, it) { return s + it.chars; }, 0);
    var totalSec = D.LIB.reduce(function (s, it) { return s + it.durSec; }, 0);
    var body = slice.length
      ? (state.sort === "long" || state.sort === "short"
        /* 按时长排序时不按时间分组，否则分组会盖掉排序 */
        ? (state.libview === "card" ? '<div class="lib-grid">' + slice.map(libCard).join("") + "</div>"
          : '<div class="lib-list">' + slice.map(libRow).join("") + "</div>")
        : (state.sort === "old" ? ["更早", "本周"] : ["本周", "更早"]).map(function (g) {
          var arr = slice.filter(function (it) { return it.group === g; });
          if (!arr.length) return "";
          return '<p class="group-title">' + g + " · " + arr.length + " 篇</p>" +
            (state.libview === "card" ? '<div class="lib-grid">' + arr.map(libCard).join("") + "</div>"
              : '<div class="lib-list">' + arr.map(libRow).join("") + "</div>");
        }).join(""))
      : libEmpty(hasFilters);

    var sel = function (id, opts, cur) {
      return '<select class="sel" id="' + id + '" aria-label="' + id + '">' + opts.map(function (o) {
        return '<option value="' + o[0] + '"' + (o[0] === cur ? " selected" : "") + ">" + o[1] + "</option>";
      }).join("") + "</select>";
    };
    var platforms = [["all", "全部平台"]].concat(D.LIB.map(function (it) { return [it.platform, it.platform]; })
      .filter(function (v, i, a) { return a.findIndex(function (x) { return x[0] === v[0]; }) === i; }));
    var types = [["all", "全部类型"]].concat(D.STYLE_TYPES.map(function (t) { return [t.label, t.label]; }));
    var depths = [["all", "全部深度"]].concat(D.DEPTHS.map(function (t) { return [t.label, t.label]; }));
    var tags = [["all", "全部标签"]].concat(D.LIB.reduce(function (acc, it) {
      it.tags.forEach(function (t) { if (acc.indexOf(t) < 0) acc.push(t); });
      return acc;
    }, []).map(function (t) { return [t, t]; }));
    var cols = [["all", "全部合集"]].concat(D.COLLECTIONS.map(function (c) { return [c, c]; }));

    return '<div class="lib-head"><div><h1>笔记库</h1>' +
      '<p class="stat">' + D.LIB.length + " 篇 · 总时长 " + Math.floor(totalSec / 3600) + " 小时 " +
      Math.round((totalSec % 3600) / 60) + " 分 · 共 " + fmt(totalChars) + " 字 · " +
      D.LIB.filter(function (x) { return x.unread; }).length + " 篇未读</p></div>" +
      '<button class="btn btn-outline" data-act="batch">' + (state.batch ? "退出批量" : "批量管理") + "</button></div>" +
      '<div class="lib-tools">' +
      '<div class="search"><span class="t-caption">⌕</span><input id="searchInput" placeholder="搜标题、来源、标签…" value="' + esc(state.keyword) + '" aria-label="搜索笔记库"></div>' +
      sel("lplatform", platforms, state.lplatform) + sel("ltype", types, state.ltype) + sel("ldepth", depths, state.ldepth) +
      sel("lrange", [["all", "全部时间"], ["today", "今天"], ["7d", "近 7 天"], ["30d", "近 30 天"]], state.lrange) +
      sel("ltag", tags, state.ltag) + sel("lcol", cols, state.lcol) +
      sel("lsort", [["new", "最近整理"], ["old", "最早整理"], ["long", "时长最长"], ["short", "时长最短"]], state.sort) +
      '<div class="seg" aria-label="视图"><button data-act="libview" data-v="card" aria-pressed="' + (state.libview === "card") + '">卡片</button>' +
      '<button data-act="libview" data-v="list" aria-pressed="' + (state.libview === "list") + '">列表</button></div>' +
      (state.batch ? '<span class="t-caption" id="batchCount">已选 ' + selCount + " 篇</span>" +
        '<button class="btn btn-outline btn-sm" data-act="batch-export">批量导出</button>' +
        '<button class="btn btn-outline btn-sm" data-act="batch-tag">批量加标签</button>' +
        '<button class="btn btn-outline btn-sm" data-act="batch-delete">删除</button>' : "") +
      "</div>" +
      '<div class="filter-row"><div class="seg" aria-label="筛选">' +
      [["all", "全部", D.LIB.length], ["unread", "未读", D.LIB.filter(function (x) { return x.unread; }).length],
       ["src", "有原文", D.LIB.filter(function (x) { return x.src; }).length],
       ["srcfail", "原文失败", D.LIB.filter(function (x) { return x.srcState === "failed"; }).length],
       ["fav", "收藏", D.LIB.filter(function (x) { return x.fav; }).length]].map(function (f) {
        return '<button data-act="filter" data-v="' + f[0] + '" aria-pressed="' + (state.filter === f[0]) + '">' + f[1] + " " + f[2] + "</button>";
      }).join("") + "</div>" +
      '<span class="t-caption">' + (hasFilters ? "已筛选 " + total + " 篇" : "失败与进行中在生成页，不进笔记库") + "</span></div>" +
      body +
      (total > PAGE_SIZE ? '<div class="pager"><button class="btn btn-outline btn-sm" data-act="page-prev"' + (state.lpage <= 1 ? " disabled" : "") + ">上一页</button>" +
        '<span class="num">' + state.lpage + " / " + pages + "</span>" +
        '<button class="btn btn-outline btn-sm" data-act="page-next"' + (state.lpage >= pages ? " disabled" : "") + ">下一页</button></div>" : "");
  }

  /* ---------------- 4 · 设置 ---------------- */
  function itemSub(it) {
    if (it.kind === "trans-gpu") return D.GPU[state.gpu].short;
    if (it.kind === "provider") {
      var ms = state.provModels[it.id] || [];
      return (it.broken ? "地址无效 · " : it.enabled ? "已启用 · " : "未启用 · ") + ms.length + " 个模型";
    }
    if (it.kind === "dl") return state.cookie[it.id] ? "已配置 Cookie" : it.sub;
    if (it.kind === "dl-proxy") return state.proxy.on ? "全局 · 已开启" : "全局 · 已关闭";
    return it.sub;
  }
  function formTop(title, sub, right) {
    return '<div class="form-top"><div><h2>' + title + '</h2><p class="t-caption">' + sub + "</p></div>" +
      (right ? '<span class="t-micro">' + right + "</span>" : "") + "</div>";
  }
  function notes(list) {
    if (!list || !list.length) return "";
    return '<ul class="reason-list">' + list.map(function (t) { return "<li>" + t + "</li>"; }).join("") + "</ul>";
  }

  /* 模型供应商：字段与 Provider 表一致；模型在独立表，可增删启用 */
  function formProvider(cat, it) {
    var ms = state.provModels[it.id] || [];
    var tr = state.testResult[it.id];
    var h = formTop(esc(it.name), cat.sub, (it.builtin ? "内置" : "自定义") + " · " + it.type);
    if (it.broken) {
      h += '<div class="notice danger"><span>内置地址是坏数据（<code>' + esc(it.base) + "</code>），开箱即不可用，必须手改成可用的 OpenAI 兼容端点。</span></div>";
    }
    h += '<div class="form-grid">' +
      '<div class="field"><label>供应商名称</label><input type="text" value="' + esc(it.name) + '" aria-label="供应商名称"></div>' +
      '<div class="field"><label>接口地址 base_url</label><input type="text" value="' + esc(it.base) + '" aria-label="接口地址"></div>' +
      '<div class="field"><label>API Key</label><input type="password" value="' + esc(it.key) + '" placeholder="' +
      (it.id === "ollama" ? "本地模型不需要" : "sk-…") + '" aria-label="API Key"></div>' +
      '<div class="field"><label>启用</label><div class="kv-row"><button class="switch" data-act="prov-enable" data-id="' + it.id +
      '" aria-checked="' + it.enabled + '" aria-label="启用"><i></i></button><span class="t-caption">' +
      (it.enabled ? "已启用，会出现在读法的模型下拉里" : "未启用") + "</span></div></div></div>";
    h += '<div class="sub-head">模型（一个供应商可以有多个）</div>';
    h += ms.length
      ? '<table class="rec-table"><thead><tr><th>模型名</th><th>上下文</th><th>启用</th><th></th></tr></thead><tbody>' +
        ms.map(function (m, i) {
          return "<tr><td>" + esc(m.name) + '</td><td class="num">' + m.ctx + "</td>" +
            '<td><button class="switch" data-act="model-toggle" data-id="' + it.id + '" data-i="' + i +
            '" aria-checked="' + m.on + '" aria-label="启用模型"><i></i></button></td>' +
            '<td><a class="link-quiet t-caption" data-act="model-del" data-id="' + it.id + '" data-i="' + i + '">删除</a></td></tr>';
        }).join("") + "</tbody></table>"
      : '<p class="t-meta">还没有模型。测试连接前必须至少保存一个模型。</p>';
    h += '<div class="add-row"><input id="newModel" type="text" value="' + esc(state.newModel) +
      '" placeholder="模型名，如 gpt-4o-mini 或 openai/gpt-4o" aria-label="新模型名">' +
      '<button class="btn btn-outline btn-sm" data-act="model-add" data-id="' + it.id + '">添加模型</button></div>';
    h += '<div class="sub-head">连接测试</div>' +
      '<div class="kv-row"><button class="btn btn-outline btn-sm" data-act="prov-test" data-id="' + it.id + '"' +
      (!ms.length ? " disabled" : "") + ">测试连接</button>" +
      '<span class="t-caption">' + (ms.length ? "发一条最小请求，验证密钥与地址" : "先添加一个模型才能测试") + "</span></div>" +
      (tr ? '<div class="notice ' + (tr.ok ? "info" : "danger") + '" style="margin-top:10px"><span>' + esc(tr.text) + "</span></div>" : "");
    h += '<div class="sub-head">兼容性</div>' + notes([
      "推理模型（o1 / o3 / gpt-5）不接受 temperature 与 max_tokens，程序会自动降级重试；失败卡不会显示成「模型错误」。",
      "上下文窗口默认按 32,768 估；选小窗口模型跑长视频会被切块。",
      "模型不支持图片输入时，勾选的「原片截图」会被跳过，并在产物里写明原因。",
      "带星号的密钥不会被写回，保存时不会覆盖原 key。",
      "国内访问 OpenAI / Gemini / Groq 需要全局代理（下载配置 → 网络代理）。"
    ]);
    if (it.notes && it.notes.length) h += '<div class="sub-head">这一条要注意</div>' + notes(it.notes);
    if (!it.builtin) h += '<div style="margin-top:18px"><a class="link-quiet t-caption" data-act="delete-item">删除该供应商</a></div>';
    return h;
  }
  function formCandidates(cat) {
    return formTop("待接入平台", "后端内置清单目前只有 7 家，下面是建议补入的", "未内置") +
      '<div class="notice warn"><span>这些平台后端都还没有内置；地址为示例，接入前需逐个核对。接入方式见后端清单。</span></div>' +
      '<table class="rec-table"><thead><tr><th>平台</th><th>类型</th><th>接口地址（待核对）</th><th>要点</th></tr></thead><tbody>' +
      D.PROVIDER_CANDIDATES.map(function (c) {
        return "<tr><td>" + c.nm + "</td><td>" + c.type + '</td><td class="num">' + esc(c.base) + "</td><td>" + c.note + "</td></tr>";
      }).join("") + "</tbody></table>" +
      '<p class="t-caption" style="margin-top:14px">聚合平台的模型名通常带前缀；部分不支持 temperature 或 max_tokens。' +
      "内置清单只在供应商表为空时种子一次，老库升级拿不到新增平台，需要一次补种迁移。</p>";
  }

  /* 音频转写配置：引擎与档位 / 档位下载 / 本地目录 / 自定义模型 / GPU 运行库 */
  function formTransEngine(cat) {
    var t = state.trans, local = engineLocal(t.engine), eo = engineOf(t.engine);
    var h = formTop("引擎与档位", "全局默认值；读法里留空就跟随这里", "全局");
    h += '<div class="form-grid">' +
      '<div class="field"><label>转写引擎</label><select id="trEngine" aria-label="全局转写引擎">' +
      D.ENGINES.map(function (e) {
        return '<option value="' + e.v + '"' + (t.engine === e.v ? " selected" : "") + ">" + e.label + "</option>";
      }).join("") + "</select></div>" +
      '<div class="field"><label>模型档位</label><select id="trSize" aria-label="全局模型档位"' + (local ? "" : " disabled") + ">" +
      tierOptions().map(function (o) {
        return '<option value="' + o.v + '"' + (t.size === o.v ? " selected" : "") + ">" + o.label + "</option>";
      }).join("") + "</select></div>" +
      '<div class="field"><label>转写设备</label><select id="trDevice" aria-label="全局转写设备"' + (local ? "" : " disabled") + ">" +
      D.DEVICES.map(function (x) {
        return '<option value="' + x.v + '"' + (t.device === x.v ? " selected" : "") + ">" + x.label + "</option>";
      }).join("") + "</select></div>" +
      '<div class="field"><label>语言</label><select id="trLang" aria-label="全局语言"' + (local ? "" : " disabled") + ">" +
      D.LANGS.map(function (x) {
        return '<option value="' + x.v + '"' + (t.lang === x.v ? " selected" : "") + ">" + x.label + "</option>";
      }).join("") + "</select></div></div>";
    if (eo) h += '<p class="t-caption" style="margin-top:10px">' + eo.dep + "。适合：" + eo.scene + "。</p>";
    if (!local) h += '<p class="t-caption">在线引擎由服务商自动识别语言；档位与设备只对本地 Whisper 生效，已置灰。</p>';
    h += '<div class="notice info" style="margin-top:12px"><span>默认档位是 <b>medium</b>（约 1.5 GB）：精度与体积的平衡点。<b>已拍板不再用 tiny 静默顶替</b>——' +
      "第一次使用会在生成页给一次引导下载；不想下 1.5 GB，可以换 base（约 150 MB）或改用在线引擎。</span></div>";
    h += '<div class="sub-head">五种引擎</div>' +
      '<table class="rec-table"><thead><tr><th>引擎</th><th>类型</th><th>依赖</th><th>适用场景</th></tr></thead><tbody>' +
      D.ENGINES.map(function (e) {
        return "<tr><td>" + e.label + "</td><td>" + (e.local ? "本地" : "在线") + "</td><td>" + e.dep + "</td><td>" + e.scene + "</td></tr>";
      }).join("") + "</tbody></table>";
    return h;
  }
  function formTransTiers(cat) {
    var h = formTop("模型档位", "每档一个下载按钮；下载中会轮询状态，失败会给出原因", state.tierHidden ? "8 档" : "6 档可见");
    h += '<table class="rec-table"><thead><tr><th>档位</th><th>体积</th><th>状态</th><th>官方地址</th><th></th></tr></thead><tbody>' +
      D.WHISPER_TIERS.filter(function (t) { return t.visible || state.tierHidden; }).map(function (t) {
        var st = tierState(t.v);
        var btn = st.state === "ready" ? '<span class="t-caption">已就绪</span>'
          : st.state === "downloading" ? '<button class="btn btn-outline btn-sm" disabled>下载中</button>'
          : st.state === "failed" ? '<button class="btn btn-outline btn-sm" data-act="tier-dl" data-v="' + t.v + '">重试</button>'
          : '<button class="btn btn-outline btn-sm" data-act="tier-dl" data-v="' + t.v + '">下载</button>';
        return '<tr><td class="nw">' + t.v + (t.v === state.trans.size ? ' <span class="chip">当前</span>' : "") + "</td><td class=\"nw\">" + t.size + "</td>" +
          '<td class="nw"><span class="chip ' + TIER_STATE_CHIP[st.state] + '">' + TIER_STATE_LABEL[st.state] + "</span></td>" +
          '<td><a class="link-quiet t-caption" href="' + t.url + '" target="_blank" rel="noopener">' +
          t.url.replace("https://huggingface.co/", "huggingface.co/") + "</a></td><td>" + btn + "</td></tr>" +
          (st.state === "failed" && st.error ? '<tr><td colspan="5" class="t-caption">失败原因：' + esc(st.error) + "</td></tr>" : "") +
          (t.note ? '<tr><td colspan="5" class="t-caption">' + t.note + "</td></tr>" : "");
      }).join("") + "</tbody></table>";
    h += '<div class="kv-row" style="margin-top:14px"><button class="switch" data-act="tier-hidden" aria-checked="' + state.tierHidden +
      '" aria-label="显示隐藏档位"><i></i></button><span class="t-caption">显示 large-v1 / large-v2（默认不露出）</span></div>';
    h += '<p class="t-caption" style="margin-top:14px">已下载判定：本地路径看 model.bin；Hugging Face 布局看 snapshots/&lt;hash&gt;/model.bin。' +
      "检测到可用的本地模型后不会再联网下载。</p>";
    h += '<div class="kv-row" style="margin-top:14px">' +
      '<button class="btn btn-quiet btn-sm" data-act="ob-manual">' +
      (state.obManual ? "收起手把手" : D.ONBOARD.trans.manualToggle) + "</button>" +
      '<span class="t-caption">自动下载失败、或想自己把模型放到指定目录时用</span></div>' +
      (state.obManual ? modelManualSteps() : "");
    return h;
  }
  function formTransLocal(cat) {
    var L = D.LOCAL_DIR;
    var h = formTop("本地模型目录", "已经下过模型的话，填目录就行，不用重新下载", state.rescan ? "已重扫" : "3 个可用");
    h += '<div class="field"><label>本地模型目录</label>' +
      '<input id="localDir" type="text" value="' + esc(state.localDir) + '" aria-label="本地模型目录"></div>' +
      '<div class="kv-row" style="margin-top:12px">' +
      '<button class="btn btn-outline btn-sm" data-act="local-save">保存并重新扫描</button>' +
      '<button class="btn btn-quiet btn-sm" data-act="local-reset">恢复默认</button>' +
      '<span class="t-caption">保存时会校验目录存在，并立刻重扫</span></div>';
    h += '<div class="sub-head">检测到的模型</div>' +
      '<table class="rec-table"><thead><tr><th>名称（归一化后）</th><th>来源</th><th>体积</th><th>状态</th><th>路径</th></tr></thead><tbody>' +
      L.found.map(function (f) {
        return "<tr><td>" + f.name + "</td><td>" + f.from + "</td><td>" + f.size + "</td>" +
          '<td><span class="chip ' + (f.ok ? "ok" : "warn") + '">' + (f.ok ? "可用" : "不完整") + "</span></td>" +
          '<td class="num t-caption">' + esc(f.path) + "</td></tr>" +
          (f.why ? '<tr><td colspan="5" class="t-caption">' + f.why + "（不完整的目录也会列出来，否则无从判断）</td></tr>" : "");
      }).join("") + "</tbody></table>";
    h += '<div class="sub-head">实际检查路径</div>' +
      '<div class="kv-row"><button class="btn btn-quiet btn-sm" data-act="scan-toggle" aria-expanded="' + state.scanOpen + '">' +
      (state.scanOpen ? "收起" : "展开") + "（" + L.paths.length + " 条）</button>" +
      '<span class="t-caption">「放好了却显示未下载」时，这里是唯一的排查线索</span></div>' +
      (state.scanOpen ? '<ul class="paths">' + L.paths.map(function (p) {
        return "<li>" + (p.ok ? "✓ " : "✗ ") + esc(p.p) + "</li>";
      }).join("") + "</ul>" : "");
    h += '<p class="t-caption" style="margin-top:14px">目录名会归一化：whisper-base → base、faster-whisper-large-v3-turbo-ct2 → large-v3-turbo、' +
      "models--Org--Name → Name；认不出来的原样保留，当作自定义模型。解析优先级：已存在目录 &gt; 本地就绪模型 &gt; 自定义登记 &gt; 内置映射。</p>";
    return h;
  }
  function formTransCustom(cat) {
    var h = formTop("自定义模型", "登记后自动出现在档位下拉里", state.customModels.length + " 条登记");
    h += state.customModels.length
      ? '<table class="rec-table"><thead><tr><th>名称</th><th>目标</th><th>类型</th><th></th></tr></thead><tbody>' +
        state.customModels.map(function (m) {
          return "<tr><td>" + esc(m.name) + '</td><td class="num t-caption">' + esc(m.target) + "</td><td>" + m.kind + "</td>" +
            '<td><a class="link-quiet t-caption" data-act="custom-del" data-id="' + m.id + '">删除</a></td></tr>';
        }).join("") + "</tbody></table>"
      : '<p class="t-meta">还没有登记自定义模型。</p>';
    h += '<div class="sub-head">新增一条</div>' +
      '<div class="form-grid">' +
      '<div class="field"><label>名称（会出现在档位下拉里）</label><input id="customName" type="text" placeholder="如 large-v3-int8" aria-label="自定义模型名称"></div>' +
      '<div class="field"><label>目标（Hugging Face repo_id 或本地路径）</label><input id="customTarget" type="text" placeholder="如 Systran/faster-whisper-small 或 D:\\模型\\xxx" aria-label="自定义模型目标"></div>' +
      "</div>" +
      '<div class="kv-row" style="margin-top:12px"><button class="btn btn-outline btn-sm" data-act="custom-add">登记</button>' +
      '<span class="t-caption">登记不会下载任何东西，只告诉书童去哪找</span></div>';
    return h;
  }
  function formTransGpu(cat) {
    var g = D.GPU[state.gpu];
    var h = formTop("GPU 运行库", "当前实际用的设备，以及为什么", g.device);
    h += '<div class="notice ' + (state.gpu === "missing" || state.gpu === "fail" ? "warn" : "info") + '"><span>' + g.reason + "</span></div>";
    h += '<div class="kv" style="display:flex;flex-wrap:wrap;gap:6px 18px;margin:14px 0">' +
      g.detail.map(function (x) { return '<span class="t-caption">' + x + "</span>"; }).join("") + "</div>";
    if (g.dll.length) {
      h += '<div class="sub-head">运行库检查</div>' +
        '<table class="rec-table"><thead><tr><th>文件</th><th>结果</th></tr></thead><tbody>' +
        g.dll.map(function (d) {
          return "<tr><td>" + d[0] + '</td><td><span class="chip ' + (d[1] ? "ok" : "danger") + '">' + (d[1] ? "已找到" : "未找到") + "</span></td></tr>";
        }).join("") + "</tbody></table>";
    } else if (state.gpu === "none") {
      h += '<p class="t-caption">没有显卡时不需要检查运行库，这一项留空。</p>';
    }
    if (state.gpu === "missing") {
      h += '<div class="sub-head">缺了什么、有什么影响</div><ul class="gpu-missing">' +
        g.missing.map(function (m) {
          return "<li><b>" + m.name + "</b>（" + m.files + "）：" + m.impact + "</li>";
        }).join("") + "</ul>";
      h += '<div class="sub-head">怎么补</div>' +
        '<p class="t-caption">' + D.GPU.pack.name + "：" + D.GPU.pack.contents + "，" + D.GPU.pack.size + "。" + D.GPU.pack.autoNote + "</p>" +
        gpuDownloadBox();
    }
    if (state.gpu === "fail") {
      h += '<div class="sub-head">为什么没跑完</div><p class="t-caption">' + g.failHint + "</p>" + notes(g.failManual);
    }
    if (state.gpu === "none") h += '<p class="t-caption">' + g.noneNote + "</p>";
    h += '<div class="kv-row" style="margin-top:14px">' +
      (state.gpuDl ? "" : '<button class="btn btn-outline btn-sm" data-act="gpu-recheck">重新检测</button>') +
      gpuFixActions() +
      (state.gpu === "none" ? "" : '<span class="t-caption">' + D.GPU.pack.recheckNote + "</span>") + "</div>";
    if (state.gpu === "missing" && manualShown() && !state.gpuDl) h += gpuManualSteps();
    return h;
  }
  function formTrans(cat, it) {
    if (it.kind === "trans-engine") return formTransEngine(cat);
    if (it.kind === "trans-tiers") return formTransTiers(cat);
    if (it.kind === "trans-local") return formTransLocal(cat);
    if (it.kind === "trans-custom") return formTransCustom(cat);
    return formTransGpu(cat);
  }

  /* 下载配置：逐平台凭据 + 独立全局代理；不提供后端不存在的画质 / 目录 / 重试 / 并发 */
  function formDownload(cat, it) {
    if (it.kind === "dl-proxy") {
      var p = state.proxy;
      var h = formTop("网络代理", "全局只有一个，不是按平台配置", p.on ? "已开启" : "已关闭");
      h += '<div class="kv-row"><button class="switch" data-act="proxy-toggle" aria-checked="' + p.on + '" aria-label="代理开关"><i></i></button>' +
        '<span class="t-caption">' + (p.on ? "已开启" : "已关闭") + "</span></div>" +
        '<div class="field" style="margin-top:14px"><label>代理地址</label>' +
        '<input id="proxyAddr" type="text" value="' + esc(p.addr) + '" placeholder="http://127.0.0.1:7890" aria-label="代理地址"' +
        (p.on ? "" : " disabled") + "></div>" +
        '<div class="kv-row" style="margin-top:12px"><button class="btn btn-outline btn-sm" data-act="proxy-save">保存</button>' +
        '<span class="t-caption">当前实际生效：<b>' + (p.on ? esc(p.addr) : "未启用") + "</b>（来源：" + (p.on ? D.PROXY.source : "—") + "）</span></div>";
      h += '<div class="sub-head">影响范围</div>' + notes(D.PROXY.scope) +
        '<p class="t-caption" style="margin-top:10px">' + D.PROXY.priority + "</p>";
      return h;
    }
    if (it.kind === "dl-none") {
      return formTop(it.nm, "不需要任何登录凭证", "无需凭据") +
        '<div class="notice info"><span>' + it.need + "</span></div>";
    }
    var saved = state.cookie[it.id];
    /* YouTube Cookie 已拍板由后端补 cookiefile：不再有「保存了不生效」的死配置分支 */
    var badge = it.cookie === "required" ? '<span class="chip danger">Cookie 必需</span>'
      : '<span class="chip">Cookie 可选</span>';
    var h = '<div class="form-top"><div><h2>' + it.nm + '</h2><p class="t-caption">这一平台要不要登录凭证</p></div>' +
      '<span class="form-badges">' + badge + (it.proxy ? ' <span class="chip warn">必须代理</span>' : "") + "</span></div>";
    h += '<div class="notice ' + (it.cookie === "required" ? "danger" : "info") + '"><span>' + it.need + "</span></div>";
    h += '<div class="field" style="margin-top:14px"><label>Cookie（name=value; name=value）</label>' +
      '<input id="cookieInput" type="password" value="' + (saved ? "············" : "") + '" placeholder="粘贴后保存" aria-label="Cookie"></div>' +
      '<div class="kv-row" style="margin-top:12px">' +
      '<button class="btn btn-outline btn-sm" data-act="cookie-save" data-id="' + it.id + '">保存</button>' +
      (saved ? '<button class="btn btn-quiet btn-sm" data-act="cookie-del" data-id="' + it.id + '">删除已保存的 Cookie</button>' : "") +
      '<span class="t-caption">' + (saved ? saved : "未配置") + "</span></div>";
    h += '<div class="sub-head">怎么拿到（' + it.fields + "）</div>" +
      '<div class="kv-row"><button class="btn btn-quiet btn-sm" data-act="cookie-help" data-id="' + it.id + '" aria-expanded="' +
      !!state.cookieOpen[it.id] + '">' + (state.cookieOpen[it.id] ? "收起步骤" : "展开步骤") + "</button>" +
      '<span class="t-caption">通用前置：用 Chrome / Edge 登录该网站（建议小号）→ F12 → Application → Cookies → 选中该域名</span></div>' +
      (state.cookieOpen[it.id] || !saved
        ? '<ol class="steps">' + it.steps.map(function (s) { return "<li>" + s + "</li>"; }).join("") + "</ol>"
        : "");
    if (it.privacy) h += '<div class="sub-head">隐私</div><p class="t-caption">' + it.privacy + "</p>";
    return h;
  }

  function formGeneric(cat, item) {
    var form = formTop(item.nm, cat.sub, "共 " + cat.list.length + " 项") +
      '<div class="form-grid">' + item.fields.map(fieldRow).join("") + "</div>" +
      '<div class="key-note">书童不在前端保存任何密钥，也不通过环境变量注入。团队版请在管理端配置后统一下发。</div>';
    if (state.cat === "knowledge") {
      form += '<div class="sub-head">最近导出</div><table class="rec-table"><thead><tr><th>时间</th><th>笔记</th><th>内容</th><th>结果</th></tr></thead><tbody>' +
        D.EXPORTS.map(function (r) {
          return "<tr><td>" + r[0] + "</td><td>" + r[1] + "</td><td>" + r[2] + "</td><td>" + r[3] + "</td></tr>";
        }).join("") + "</tbody></table>";
    }
    return form;
  }

  function pageSet() {
    var cat = D.SETTINGS[state.cat];
    var item = null;
    for (var i = 0; i < cat.list.length; i++) if (cat.list[i].id === state.item) item = cat.list[i];
    if (!item && cat.list.length) item = cat.list[0];
    var cats = D.SET_GROUPS.map(function (g) {
      return '<div class="grp">' + g.grp + "</div>" + g.items.map(function (x) {
        return '<button data-act="set-cat" data-cat="' + x[0] + '" aria-current="' + (state.cat === x[0]) + '">' + x[1] + "</button>";
      }).join("");
    }).join("");
    var list = cat.list.map(function (it) {
      return '<button data-act="set-item" data-item="' + it.id + '" aria-current="' + (item && it.id === item.id) + '">' +
        '<span class="nm">' + it.nm + '</span><span class="sub">' + itemSub(it) + "</span></button>";
    }).join("");
    var form;
    if (cat.about) {
      form = formTop("关于", cat.sub, "") +
        [["版本", "1.0.0"], ["许可", "SIL OFL 1.1（字体）· 项目许可见 LICENSE"], ["仓库", "leileistart/BiliNote-Optimized"],
         ["署名", "书童 Pageboy"], ["问题与建议", "GitHub Issues"]].map(function (r) {
          return '<div class="about-row"><b>' + r[0] + "</b><span>" + r[1] + "</span></div>";
        }).join("");
    } else if (cat.kind === "providers") {
      form = item.kind === "provider-candidates" ? formCandidates(cat) : formProvider(cat, item);
    } else if (cat.kind === "transcriber") {
      form = formTrans(cat, item);
    } else if (cat.kind === "download") {
      form = formDownload(cat, item);
    } else {
      form = formGeneric(cat, item);
    }
    return '<div class="lib-head"><div><h1>设置</h1><p class="stat">配置只存在这台机器上。</p></div></div>' +
      todoLine(true) +
      '<div class="set-wrap"><div class="set-cats">' + cats + "</div>" +
      '<div class="set-list">' + (list || '<div class="cat-note" style="padding:18px">本组没有可选项</div>') + "</div>" +
      '<div class="set-form">' + form +
      '<div class="set-save"><span class="t-caption">' + (state.dirty ? "有 " + state.dirty + " 处未保存的改动" : "全部已保存") + "</span>" +
      '<div class="acts"><a class="link-quiet t-caption" data-act="reset">取消</a>' +
      '<button class="btn btn-solid" data-act="save">保存更改</button></div></div>' +
      "</div></div>";
  }

  /* ---------------- 任务：五步状态点（任务抽屉里用） ---------------- */
  function stageTrack(t) {
    if (typeof t.stage !== "number") return "";
    return '<div class="stage-track">' + D.STAGES.map(function (s, i) {
      var st = i < t.stage ? "done" : i === t.stage ? "now" : "wait";
      if (t.state === "done") st = "done";
      if (t.state === "queued") st = "wait";
      return '<span data-s="' + st + '">' + s + "</span>";
    }).join("") + "</div>";
  }

  /* ---------------- 抽屉 / 对话框 / 搜索面板 ---------------- */
  function openSheet(html) { $("#sheetPanel").innerHTML = html; $("#sheet").setAttribute("data-open", "true"); }
  function closeSheet() { $("#sheet").setAttribute("data-open", "false"); }
  function sheetHead(title, sub) {
    return '<div class="panel-head"><div><h2 class="t-title-m">' + title + '</h2>' +
      '<p class="t-caption" style="margin:6px 0 0">' + sub + "</p></div>" +
      '<button class="btn btn-outline btn-sm" data-act="close-sheet">收起</button></div>';
  }
  function openDialog(html) { $("#dialogBox").innerHTML = html; $("#dialog").setAttribute("data-open", "true"); }
  function closeDialog() { $("#dialog").setAttribute("data-open", "false"); }

  /* 抽屉重绘时保持滚动位置，避免每改一项就跳回顶部 */
  function reSheet(html) {
    var panel = $("#sheetPanel"), keep = panel ? panel.scrollTop : 0;
    openSheet(html);
    if (panel) panel.scrollTop = keep;
  }

  function openDufa() {
    var d = state.dufa, dep = curDepth();
    var longVideo = EP.durSec >= 1500;
    var audio = state.platform === "小宇宙";

    var models = modelOptions();
    var modelSel = '<div class="field"><select id="dufaModel" aria-label="模型">' + models.map(function (m) {
      return '<option value="' + m.v + '"' + (m.v === d.model ? " selected" : "") + ">" + m.label + "</option>";
    }).join("") + "</select></div>" +
      (models.length ? "" : '<p class="t-caption">没有已启用的模型：到「设置 → 模型供应商」启用一个模型。</p>');

    var types = D.STYLE_TYPES.map(function (t) {
      return '<button class="choice" data-act="dufa-type" data-v="' + t.v + '" aria-pressed="' + (d.type === t.v) + '">' +
        '<span class="nm">' + t.label + (t.primary ? "" : '<span class="bd">更多</span>') + "</span>" +
        '<span class="ds">' + t.desc + "</span></button>";
    }).join("");

    /* 深度：标签给基准区间，副标题给「本篇预计字数」与密度要求；两者打架时直接说 */
    var depths = D.DEPTHS.map(function (t) {
      var e = depthEst(t), thin = e.need > e.hi;
      return '<button class="choice choice-row" data-act="dufa-depth" data-v="' + t.v + '" aria-pressed="' + (d.depth === t.v) + '">' +
        '<span class="nm">' + t.label + '<span class="rg">' + t.range + "</span></span>" +
        '<span class="ds">本篇约 ' + fmt(e.lo) + "~" + fmt(e.hi) + " 字</span>" +
        (thin ? '<span class="ds ds-warn">密度下限要 ' + fmt(e.need) + " 字，篇幅上沿给不到</span>" : "") +
        "</button>";
    }).join("");

    /* 笔记内容：按平台与深度配额置灰，禁用原因直接写在页面上 */
    var reasons = {};
    if (state.platform === "本地文件") reasons.link = "本地文件没有原片链接";
    if (state.platform === "小红书") reasons.link = "小红书图文不生成时间戳跳转";
    if (audio) reasons.screenshot = "纯音频没有画面可截图";
    if (dep.quota === 0) reasons.screenshot = "精简档不插图（截图配额 0 张）";
    var fmts = D.FORMATS.map(function (f) {
      var off = !!reasons[f.v];
      return '<button class="opt" data-act="dufa-format" data-v="' + f.v + '" aria-checked="' + !!d.formats[f.v] + '"' +
        (off ? ' aria-disabled="true"' : "") + ">" + f.label + "</button>";
    }).join("");
    var reasonList = Object.keys(reasons).map(function (k) {
      var label = D.FORMATS.filter(function (f) { return f.v === k; })[0].label;
      return "<li>「" + label + "」" + reasons[k] + "</li>";
    }).join("");

    var tiers = D.TIERS.map(function (t) {
      return '<button class="choice" data-act="dufa-tier" data-v="' + t.v + '" aria-pressed="' + (d.tier === t.v) + '">' +
        '<span class="nm">' + t.label + '</span><span class="ds">' + t.desc + "</span></button>";
    }).join("");

    var quals = D.QUALITY.map(function (t) {
      return '<button class="choice" data-act="dufa-quality" data-v="' + t.v + '" aria-pressed="' + (d.quality === t.v) + '">' +
        '<span class="nm">' + t.label + '</span><span class="ds">' + t.desc + "</span></button>";
    }).join("");

    var grids = [[1, 1], [2, 2], [2, 3], [3, 3]];
    var gridSel = '<div class="field"><label>拼图网格</label><select id="dufaGrid" aria-label="拼图网格">' +
      grids.map(function (g) {
        var v = g[0] + "x" + g[1];
        return '<option value="' + v + '"' + (d.grid[0] + "x" + d.grid[1] === v ? " selected" : "") + ">" +
          g[0] + " × " + g[1] + "（" + (g[0] * g[1]) + " 帧）</option>";
      }).join("") + "</select></div>";

    var video = '<div class="kv-row"><button class="switch" data-act="dufa-video" aria-checked="' + d.video + '"' +
      (audio ? ' aria-disabled="true"' : "") + ' aria-label="视频理解"><i></i></button>' +
      '<span class="kv-text"><b>视频理解</b><span class="t-caption">把抽帧拼图交给模型辅助总结，与「原片截图」互不依赖</span></span></div>' +
      (audio ? '<p class="t-caption">小宇宙是纯音频内容，没有画面可供分析。</p>' : "") +
      (d.video && !audio
        ? '<div class="form-grid" style="margin-top:10px">' +
          '<div class="field"><label>抽帧间隔（1~30 秒）</label>' +
          '<input id="dufaInterval" type="number" min="1" max="30" value="' + d.videoInterval + '" aria-label="抽帧间隔"></div>' +
          gridSel + "</div>"
        : "");

    /* 转写策略：四项都是下拉，取值与后端校验一一对应 */
    var effEngine = d.engine || state.trans.engine;
    var local = engineLocal(effEngine);
    var eo = engineOf(effEngine);
    var engineSel = '<div class="field"><label>转写引擎</label><select id="dufaEngine" aria-label="转写引擎">' +
      '<option value=""' + (!d.engine ? " selected" : "") + ">跟随全局（" + engineLabel(state.trans.engine) + "）</option>" +
      D.ENGINES.map(function (e) {
        return '<option value="' + e.v + '"' + (d.engine === e.v ? " selected" : "") + ">" + e.label + "</option>";
      }).join("") + "</select></div>";
    var sizeSel = '<div class="field"><label>模型档位</label><select id="dufaSize" aria-label="模型档位"' +
      (local ? "" : " disabled") + ">" +
      '<option value=""' + (!d.size ? " selected" : "") + ">跟随全局（" + state.trans.size + "）</option>" +
      tierOptions().map(function (o) {
        return '<option value="' + o.v + '"' + (d.size === o.v ? " selected" : "") + ">" + o.label + "</option>";
      }).join("") + "</select></div>";
    var deviceSel = '<div class="field"><label>转写设备</label><select id="dufaDevice" aria-label="转写设备"' +
      (local ? "" : " disabled") + ">" +
      D.DEVICES.map(function (x) {
        return '<option value="' + x.v + '"' + (d.device === x.v ? " selected" : "") + ">" + x.label + "</option>";
      }).join("") + "</select></div>";
    var langSel = '<div class="field"><label>语言</label><select id="dufaLang" aria-label="语言"' +
      (local ? "" : " disabled") + ">" +
      D.LANGS.map(function (x) {
        return '<option value="' + x.v + '"' + (d.lang === x.v ? " selected" : "") + ">" + x.label + "</option>";
      }).join("") + "</select></div>";

    var chosenSize = d.size || state.trans.size;
    var st = tierState(chosenSize);
    var meta = D.WHISPER_TIERS.filter(function (t) { return t.v === chosenSize; })[0];
    var sizeWarn = "";
    if (local && st && st.state !== "ready") {
      sizeWarn = '<div class="notice warn" style="margin-top:10px"><span>「' + chosenSize + "」" + TIER_STATE_LABEL[st.state] +
        (meta && meta.size !== "—" ? "（" + meta.size + "）" : "") +
        (st.state === "failed" && st.error ? "：" + st.error : "") +
        "。首次转写会先下载它，网络差时容易中断。</span>" +
        '<button class="btn btn-outline btn-sm" data-act="dufa-online">改用在线引擎</button></div>';
    }

    reSheet(sheetHead("读法", "只影响这一篇；留空的项跟随「设置」里的全局值") +
      '<div class="sub-head">模型</div>' + modelSel +
      '<div class="sub-head">笔记类型</div><div class="choice-grid">' + types + "</div>" +
      '<div class="sub-head">笔记深度</div><div class="choice-grid one">' + depths + "</div>" +
      '<p class="t-caption" style="margin-top:8px">篇幅按时长放大：超过 16 分钟后按 √(时长 ÷ 16) 放大，最多 3 倍。本篇 ' +
      EP.dur + "，放大约 " + scaleOf(EP.durSec).toFixed(2) + " 倍。深度只管写多细，缺省按「标准」，不受长视频质量档影响。</p>" +
      '<div class="sub-head">笔记内容</div><div class="opt-row">' + fmts + "</div>" +
      (reasonList ? '<ul class="reason-list">' + reasonList + "</ul>" : "") +
      '<p class="t-caption" style="margin-top:8px">「原片截图」的张数随深度自动控制：精简 0 张 / 标准 6 张 / 详细 12 张。</p>' +
      (longVideo
        ? '<div class="sub-head">长视频质量档</div><div class="choice-grid three">' + tiers + "</div>" +
          '<p class="t-caption" style="margin-top:8px">本篇超过 25 分钟，走分层摘要管线（章节卡 → 线索 → 成稿）。这一项只决定章节卡怎么切、要不要多调一次模型；' +
          "「笔记深度」只决定写多细。<b>两者互不影响</b>：质量档不会再悄悄改变笔记深度（后端那行兜底已按拍板移除），深度缺省一律按「标准」并在结果里回显。</p>"
        : '<p class="t-caption" style="margin-top:14px">本篇不到 25 分钟，不走长视频管线，「长视频质量档」不生效。</p>') +
      '<div class="sub-head">下载质量</div><div class="choice-grid three">' + quals + "</div>" +
      '<div class="sub-head">视频理解</div>' + video +
      '<div class="sub-head">转写策略</div>' +
      '<p class="t-caption" style="margin:0 0 10px">只影响本次任务；留空则跟随「设置 → 音频转写配置」的全局值。改引擎不会改笔记风格。</p>' +
      '<div class="form-grid">' + engineSel + sizeSel + deviceSel + langSel + "</div>" +
      (eo ? '<p class="t-caption" style="margin-top:8px">' + eo.dep + "。适合：" + eo.scene + "。</p>" : "") +
      (!local ? '<p class="t-caption">在线引擎由服务商自动识别语言；模型档位与设备只对本地 Whisper 生效，已置灰。</p>' : "") +
      sizeWarn +
      '<div class="sub-head">备注</div>' +
      '<div class="field"><input type="text" value="' + esc(d.extras) + '" placeholder="会追加到 Prompt 末尾" aria-label="备注"></div>' +
      '<div class="sheet-foot"><span class="t-caption">默认值与真实表单一致：格式默认仅正文、下载质量均衡、视频理解关闭。</span>' +
      '<button class="btn btn-outline btn-sm" data-act="dufa-reset">恢复默认</button></div>');
  }
  function openTranscript() {
    var q = state.trQuery.trim().toLowerCase();
    var rows = D.TR.filter(function (t) { return !q || t[2].toLowerCase().indexOf(q) >= 0; });
    openSheet(sheetHead("查看转写 · " + EP.trSegs + " 段", "机器记录，未校对 · 只在怀疑整理出错时进入") +
      '<div class="tr-tools"><div class="search"><span class="t-caption">⌕</span>' +
      '<input id="trInput" placeholder="搜转写内容…" value="' + esc(state.trQuery) + '" aria-label="搜索转写"></div>' +
      '<span class="t-caption">' + rows.length + " / " + D.TR.length + " 段</span></div>" +
      (rows.length ? rows.map(function (t) {
        return '<div class="tr-row" data-hit="' + (!!q) + '"><span class="t">' + t[0] + "</span>" +
          '<span class="x">' + esc(t[2]) + "</span></div>";
      }).join("") : '<p class="t-meta">没有匹配的转写内容。</p>') +
      '<p class="t-caption" style="margin-top:18px">仅渲染前 ' + D.TR.length + " 段，共 " + EP.trSegs +
      " 段。转写是原始素材：口语、重复与断句都保留，整理成原文时才会去掉。</p>");
  }
  function openChat() {
    var msgs = D.CHAT.map(function (m) {
      if (m.role === "me") return '<div class="msg me">' + esc(m.text) + "</div>";
      return '<div class="msg">' + m.text.replace(/\*\*(.+?)\*\*/g, "<b>$1</b>") +
        '<div class="src">' + m.sources.map(function (s) { return '<span class="chip">' + s + "</span>"; }).join("") + "</div></div>";
    }).join("");
    openSheet(sheetHead("问答", "基于这一篇的笔记 · 回答会标出引用来源") +
      '<div class="chat">' + msgs + "</div>" +
      '<div class="chat-send"><input id="chatInput" placeholder="就这篇笔记提问…" aria-label="提问">' +
      '<button class="btn btn-solid btn-sm" data-act="chat-send">发送</button></div>' +
      '<p class="t-caption" style="margin-top:14px">问答只读这一篇，不跨笔记检索。</p>');
  }
  function openTocSheet() {
    openSheet(sheetHead("目录", EP.sections + " 节") +
      D.SECTIONS.map(function (s) {
        return '<button class="pal-row" data-act="toc-jump" data-id="' + s.id + '"><span class="k">' + s.no + "</span><span class=\"t\">" + s.title + "</span></button>";
      }).join(""));
  }
  function openResultDir() {
    openDialog('<h2 class="t-title-m">结果所在目录</h2>' +
      '<p class="t-meta" style="margin:10px 0 18px">浏览器不能直接打开服务器目录，下面是真实文件路径，可复制后自行打开。</p>' +
      [["笔记", "note_results/" + EP.id + "/note.md"], ["原文", "note_results/" + EP.id + "/verbatim.md"],
       ["转写", "note_results/" + EP.id + "/transcript.json"]].map(function (r) {
        return '<div class="field"><label>' + r[0] + '</label><input type="text" readonly value="' + r[1] + '"></div>';
      }).join("") +
      '<div style="display:flex;justify-content:flex-end;gap:12px;margin-top:18px">' +
      '<button class="btn btn-outline" data-act="close-dialog">关闭</button>' +
      '<button class="btn btn-solid" data-act="copy-path">复制全部路径</button></div>');
  }
  function renderPalette() {
    var q = state.palQuery.trim().toLowerCase();
    var rows = INDEX.filter(function (r) {
      return !q || (r.t + " " + r.s + " " + r.k).toLowerCase().indexOf(q) >= 0;
    });
    $("#palList").innerHTML = rows.length ? rows.map(function (r) {
      return '<button class="pal-row" data-act="pal-go" data-go="' + r.go + '"' +
        (r.id ? ' data-id="' + r.id + '"' : "") +
        (r.cat ? ' data-cat="' + r.cat + '"' : "") +
        (r.item ? ' data-item="' + r.item + '"' : "") +
        (r.task ? ' data-task="' + r.task + '"' : "") + '>' +
        '<span class="k">' + r.k + '</span><span class="t">' + esc(r.t) + '</span><span class="s">' + esc(r.s) + "</span></button>";
    }).join("") : '<p class="t-meta" style="padding:10px">没有匹配项。</p>';
  }

  /* ---------------- 渲染 ---------------- */
  function render() {
    $("#view").innerHTML = state.page === "gen" ? pageGen() : state.page === "read" ? pageRead()
      : state.page === "lib" ? pageLib() : state.page === "onboard" ? pageOnboard() : pageSet();
    renderDegraded();
    renderTaskbar();
    document.documentElement.setAttribute("data-theme", state.night ? "night" : "day");
    document.body.classList.toggle("is-narrow", state.narrow);
    $$("#nav a").forEach(function (a) {
      var active = state.page === "read" ? "lib" : state.page === "onboard" ? "" : state.page;
      if (a.getAttribute("data-go") === active) a.setAttribute("aria-current", "page");
      else a.removeAttribute("aria-current");
    });
    syncSwitcher();
    if (state.page === "read" && state.mode !== "fail" && !state.mindmap) updateProgress(true);
    if (state.page === "gen") updateTaskFill();
    setTimeout(function () {
      /* 兜底：环境不推进 transition 时，直接把目标高度落到位；随后把过渡还给样式表，滚动时仍然平滑 */
      $$(".zhu", $("#view")).forEach(function (el) {
        var px = el.getAttribute("data-px");
        el.style.transition = "none";
        if (px) el.style.height = px + "px";
        void el.offsetHeight;
        requestAnimationFrame(function () { el.style.transition = ""; });
      });
      countZhu();
    }, 700);
    syncHash();
  }
  function countZhu() {
    var n = $$(".zhu,.zhu-tick", $("#view")).filter(function (e) { return e.getBoundingClientRect().height > 0; }).length;
    $("#zhuCheck").textContent = n + " 条";
  }
  function syncSwitcher() {
    var map = { page: state.page, mode: state.mode, task: state.taskState, failkey: state.failKey,
      libview: state.libview, src: state.srcOverride, srcskip: state.srcSkip, gpu: state.gpu,
      gpudl: state.gpuDl || "none", gpusrc: state.gpuSrc ? "have" : "none" };
    $$("[data-sw]").forEach(function (g) {
      var k = g.getAttribute("data-sw");
      $$("button", g).forEach(function (b) { b.setAttribute("aria-pressed", String(b.getAttribute("data-v") === map[k])); });
    });
    $("#swNarrow").setAttribute("aria-checked", String(state.narrow));
    $("#swNight").setAttribute("aria-checked", String(state.night));
    $("#swDegraded").setAttribute("aria-checked", String(state.degraded));
    var sf = $("#swFirst"); if (sf) sf.setAttribute("aria-checked", String(onboardSeen()));
    var ss = $("#swSeen"); if (ss) ss.textContent = onboardSeen() ? "已标记" : "未标记";
  }
  function syncHash() {
    var h = "#" + state.page;
    if (state.page === "read") h = "#read/" + state.mode;
    if (state.page === "lib" && state.libview === "list") h = "#lib/list";
    if (state.narrow) h += "/narrow";
    if (location.hash !== h) history.replaceState(null, "", h);
  }
  function syncPops() {
    $$(".export-pop").forEach(function (p) {
      var k = p.getAttribute("data-pop");
      p.setAttribute("data-open", String(k === "more" ? state.moreOpen : state.exportOpen));
    });
  }
  function goPage(p, id) {
    if (id) state.docId = id;
    /* 主动离开引导页（完成 / 跳过 / 点导航）就算看过，下次不再自动挡在前面 */
    if (state.page === "onboard" && p !== "onboard") markOnboardSeen();
    state.page = p; state.exportOpen = false; state.moreOpen = false; state.mindmap = false;
    state.threadFirst = (p === "read");
    if (p === "read") state.doneBar = false;
    render(); window.scrollTo(0, 0);
  }
  function updateProgress(first) {
    var body = $("#noteBody") || $("#srcBody"), fill = $("#readFill");
    if (!body || !fill) return;
    var r = body.getBoundingClientRect();
    var eye = window.innerHeight * 0.35;
    var seen = Math.min(Math.max(eye - r.top, 0), r.height);
    var pct = r.height ? Math.round(seen / r.height * 100) : 0;
    pct = Math.max(2, Math.min(100, pct));
    state.readPct = pct;
    var host = fill.parentElement || body;
    var px = Math.round(host.getBoundingClientRect().height * pct / 100);
    fill.setAttribute("data-px", String(px));
    if (first) requestAnimationFrame(function () { requestAnimationFrame(function () { fill.style.height = px + "px"; }); });
    else fill.style.height = px + "px";
    state.threadFirst = false;
  }
  function updateTaskFill() {
    var card = $("#taskCard"), fill = $("#taskFill");
    if (!card || !fill) return;
    var t = curTask();
    if (!t) return;
    var px = Math.round(card.getBoundingClientRect().height * (t.state === "failed" ? 0 : t.progress) / 100);
    fill.setAttribute("data-px", String(px));
    fill.style.height = px + "px";
  }

  /* ---------------- 事件 ---------------- */
  document.addEventListener("click", function (e) {
    var actEl = e.target.closest("[data-act]");
    var go = e.target.closest("[data-go]");
    /* 卡片里的操作（勾选、收藏）优先于卡片自身的跳转 */
    if (go && (!actEl || actEl === go)) {
      e.preventDefault();
      var id = go.getAttribute("data-id"), cat = go.getAttribute("data-cat");
      var item = go.getAttribute("data-item"), task = go.getAttribute("data-task");
      if (cat) { state.cat = cat; state.item = item || (D.SETTINGS[cat].list.length ? D.SETTINGS[cat].list[0].id : null); }
      if (task) { state.taskState = task; }
      if (id && go.getAttribute("data-go") === "read") { state.mode = "note"; state.doneBar = (id === "ep4"); }
      goPage(go.getAttribute("data-go"), id);
      closePalette();
      return;
    }
    var el = actEl;
    if (!el) return;
    var act = el.getAttribute("data-act");
    switch (act) {
      case "start":
        if (needModel()) {
          toast("转写模型 " + state.trans.size + " 还没就绪：到「设置 → 音频转写配置」下载，或重新打开设置引导");
          break;
        }
        if (state.taskState === "done") { state.taskState = "running"; state.progress = 8; render(); toast("已提交 · 解析链接"); }
        else { state.taskState = "running"; render(); toast("已提交 · 解析链接"); }
        break;
      case "ob-open": state.ob.step = 1; goPage("onboard"); break;
      case "ob-step": state.ob.step = +el.getAttribute("data-v"); render(); window.scrollTo(0, 0); break;
      case "ob-prev": state.ob.step = Math.max(1, state.ob.step - 1); render(); window.scrollTo(0, 0); break;
      case "ob-next": state.ob.step = Math.min(4, state.ob.step + 1); render(); window.scrollTo(0, 0); break;
      case "ob-skip": state.ob.skipped = true; goPage("set"); toast("已跳过 · 没配的项列在设置页顶部"); break;
      case "ob-finish": state.ob.done = true; state.ob.skipped = false; goPage("gen"); toast("配置完成 · 可以开始读了"); break;
      case "ob-prov":
        state.ob.prov = el.getAttribute("data-v"); state.ob.tested = null;
        state.ob.base = ""; state.ob.model = ""; state.ob.key = ""; render(); break;
      case "ob-test":
        var opv = provById(state.ob.prov);
        if (opv && opv.broken) state.ob.tested = { ok: false, text: D.ONBOARD.model.broken };
        else if (state.ob.prov !== "ollama" && !state.ob.key) state.ob.tested = { ok: false, text: D.ONBOARD.model.noKey };
        else if (!state.ob.model) state.ob.tested = { ok: false, text: D.ONBOARD.model.noModel };
        else state.ob.tested = { ok: true, text: D.ONBOARD.model.ok + "（演示稿不真的发请求）" };
        render(); break;
      case "ob-manual": state.obManual = !state.obManual; render(); break;
      case "ob-size-base": state.trans.size = "base"; render(); toast("已换到 base（约 150 MB）"); break;
      case "ob-engine-online": state.trans.engine = "bcut"; state.trans.device = "auto"; render();
        toast("已改用必剪（在线）· 音频会上传到对方服务器"); break;
      case "todo-close": state.todoClosed = true; render(); break;
      case "device-toggle": state.deviceOpen = !state.deviceOpen; render(); break;
      /* 重新检测：只刷新结论，不伪造成功；四种结论各给一句话 */
      case "gpu-recheck":
        render();
        toast(state.gpu === "ok" ? "已重新检测 · GPU 加速可用"
          : state.gpu === "missing" ? "已重新检测 · 仍缺 " + D.GPU[state.gpu].missing.map(function (m) { return m.name; }).join("、")
          : state.gpu === "none" ? "已重新检测 · 未检测到 NVIDIA 显卡，继续用 CPU"
          : "已重新检测 · 探测仍未跑完，先按 CPU 处理");
        break;
      case "gpu-dl":
        if (!autoAvailable()) {
          state.gpuDl = "unavailable"; render();
          toast("后端暂无下载源 · 请按手动步骤安装");
          break;
        }
        startGpuDownload();
        break;
      case "gpu-dl-cancel":
        clearInterval(gpuTimer);
        state.gpuDl = ""; state.gpuPct = 0; render();
        toast("已取消下载 · 运行库仍然缺失，可稍后再试或手动安装");
        break;
      case "gpu-admin":
        toast("需要你在系统弹窗里确认授权，确认后自动继续下载（演示稿不真的提权）");
        break;
      case "gpu-manual": state.gpuManual = !manualShown(); render(); break;
      case "gpu-installed":
        state.gpu = "ok"; state.gpuDl = ""; state.gpuManual = null; state.gpuPct = 0; render();
        toast("已重新检测 · 运行库齐全，GPU 加速可用");
        break;
      case "clear-upload": state.genUpload = ""; render(); break;
      case "fix-platform": state.platform = state.genMismatch; state.genMismatch = ""; render(); toast("平台已更正"); break;
      case "dufa": openDufa(); break;
      case "dufa-type": state.dufa.type = el.getAttribute("data-v"); openDufa(); break;
      case "dufa-depth": state.dufa.depth = el.getAttribute("data-v"); openDufa(); break;
      case "dufa-tier": state.dufa.tier = el.getAttribute("data-v"); openDufa(); break;
      case "dufa-quality": state.dufa.quality = el.getAttribute("data-v"); openDufa(); break;
      case "dufa-video":
        if (el.getAttribute("aria-disabled") === "true") { toast("纯音频没有画面可供分析"); break; }
        state.dufa.video = !state.dufa.video; openDufa(); break;
      case "dufa-online":
        state.dufa.engine = "bcut"; state.dufa.size = ""; state.dufa.device = "auto";
        openDufa(); toast("已改用必剪（在线）· 不需要下载模型"); break;
      case "dufa-reset":
        state.dufa = {
          model: "deepseek-chat", type: "general", depth: "standard",
          formats: { toc: false, summary: false, link: false, screenshot: false },
          quality: "medium", tier: "standard", video: false, videoInterval: D.VIDEO.interval,
          grid: D.VIDEO.grid.slice(), extras: "", engine: "", size: "", device: "auto", lang: "auto"
        };
        openDufa(); toast("已恢复默认读法"); break;
      case "dufa-format":
        if (el.getAttribute("aria-disabled") === "true") { toast("该选项在当前平台不可用"); break; }
        var fv = el.getAttribute("data-v");
        state.dufa.formats[fv] = !state.dufa.formats[fv]; openDufa(); break;
      case "log-toggle": state.logOpen = !state.logOpen; render(); break;
      case "stall-wait": toast("已继续等待 · 卡住提示暂时收起"); break;
      case "stall-cpu": state.taskState = "running"; render(); toast("已改用 CPU 继续 · 复用已下载音频"); break;
      case "stall-restart": state.taskState = "running"; state.progress = 0; render(); toast("已从头重来"); break;
      case "fail-primary":
        if (state.failKey === "cookie") { state.cat = "download"; state.item = "xhs"; goPage("set"); toast("已跳到「下载配置 → 小红书」"); }
        else if (state.failKey === "gpu") { state.taskState = "running"; render(); toast("已复用已转写内容继续"); }
        else toast("已在后台继续下载转写模型");
        break;
      case "fail-secondary":
        if (state.failKey === "model") { state.cat = "trans"; state.item = "tiers"; goPage("set"); }
        else { state.taskState = "running"; state.progress = 0; render(); toast("已从头重来"); }
        break;
      case "open-tasks": openTasks(); break;
      case "more": state.moreOpen = !state.moreOpen; state.exportOpen = false; syncPops(); break;
      case "src-retry": toast("已重新整理原文 · 复用已保存的转写"); break;
      case "mode":
        if (el.getAttribute("aria-disabled") === "true") { toast("原文未整理完成，对照不可用"); break; }
        state.mode = el.getAttribute("data-v"); state.mindmap = false; state.threadFirst = true; render(); window.scrollTo(0, 0); break;
      case "mindmap": state.mindmap = !state.mindmap; render(); break;
      case "toc-sheet": openTocSheet(); break;
      case "toc-jump":
        closeSheet();
        var target = document.getElementById(el.getAttribute("data-id"));
        if (target) target.scrollIntoView({ behavior: "smooth", block: "start" });
        break;
      case "copy": toast("已复制笔记 · " + fmt(EP.chars) + " 字"); break;
      case "export": state.exportOpen = !state.exportOpen; state.moreOpen = false; syncPops(); break;
      case "export-note": state.exportOpen = false; render(); toast("导出笔记 · " + safeFile(curDoc().t) + "-笔记.md"); break;
      case "export-src": state.exportOpen = false; render(); toast("导出原文 · " + safeFile(curDoc().t) + "-原文.md"); break;
      case "export-vault": state.exportOpen = false; render(); toast("已加入知识库 · 笔记 + 原文"); break;
      case "export-dir": state.exportOpen = false; state.moreOpen = false; render(); openResultDir(); break;
      case "src-sheet": openSrcSheet(); break;
      case "deeper": state.dufa.depth = "deep"; toast("已按「详细」重写 · 会新增一个版本，不覆盖当前版本"); break;
      case "copy-path": closeDialog(); toast("路径已复制"); break;
      case "open-transcript": openTranscript(); break;
      case "open-chat": openChat(); break;
      case "chat-send": toast("演示稿不接模型 · 这里只展示引用来源的形态"); break;
      case "again": goPage("gen"); toast("已回到生成页 · 可以开始新的一篇"); break;
      case "seek": toast("跳转到时间点（原型不接播放器）"); break;
      case "para":
        $$(".para").forEach(function (p) { p.classList.remove("is-current"); });
        el.classList.add("is-current");
        if (state.mode === "compare") toast("左侧笔记已定位到对应小节");
        break;
      case "libview": state.libview = el.getAttribute("data-v"); render(); break;
      case "filter": state.filter = el.getAttribute("data-v"); state.lpage = 1; render(); break;
      case "lib-clear":
        state.keyword = ""; state.filter = "all"; state.lplatform = "all"; state.ltype = "all";
        state.ldepth = "all"; state.lrange = "all"; state.ltag = "all"; state.lcol = "all";
        state.lpage = 1; render(); break;
      case "page-prev": state.lpage = Math.max(1, state.lpage - 1); render(); break;
      case "page-next": state.lpage = state.lpage + 1; render(); break;
      case "fav":
        e.stopPropagation();
        var fid = el.getAttribute("data-id");
        D.LIB.forEach(function (it) { if (it.id === fid) it.fav = !it.fav; });
        render(); toast("已更新收藏"); break;
      case "batch": state.batch = !state.batch; state.selected = {}; render(); break;
      case "select":
        e.preventDefault(); e.stopPropagation();
        var sid = el.getAttribute("data-id");
        state.selected[sid] = !state.selected[sid];
        el.setAttribute("aria-checked", String(!!state.selected[sid]));
        var bc = $("#batchCount");
        if (bc) bc.textContent = "已选 " + Object.keys(state.selected).filter(function (k) { return state.selected[k]; }).length + " 篇";
        break;
      case "batch-export":
        toast("批量导出 " + Object.keys(state.selected).filter(function (k) { return state.selected[k]; }).length + " 篇 · 笔记 + 原文"); break;
      case "batch-tag":
        var tids = Object.keys(state.selected).filter(function (k) { return state.selected[k]; });
        if (!tids.length) { toast("还没有勾选笔记"); break; }
        openDialog('<h2 class="t-title-m">给 ' + tids.length + " 篇加标签</h2>" +
          '<p class="t-meta" style="margin:8px 0 16px">标签会写进笔记库，列表、搜索与筛选都能用。</p>' +
          '<div class="field"><label>标签（多个用空格或逗号分开）</label>' +
          '<input id="batchTagInput" type="text" placeholder="如 精读 待整理" aria-label="标签"></div>' +
          '<div style="display:flex;justify-content:flex-end;gap:12px;margin-top:18px">' +
          '<button class="btn btn-outline" data-act="close-dialog">取消</button>' +
          '<button class="btn btn-solid" data-act="batch-tag-yes">加上</button></div>'); break;
      case "batch-tag-yes":
        var rawTags = ($("#batchTagInput") || { value: "" }).value.split(/[\s,，、]+/).filter(Boolean);
        if (!rawTags.length) { toast("先写一个标签"); break; }
        var hit = 0;
        D.LIB.forEach(function (it) {
          if (!state.selected[it.id]) return;
          hit++;
          rawTags.forEach(function (t) { if (it.tags.indexOf(t) < 0) it.tags.push(t); });
        });
        closeDialog(); state.batch = false; state.selected = {}; render();
        toast("已给 " + hit + " 篇加上标签：" + rawTags.join("、")); break;
      case "batch-delete":
        var n = Object.keys(state.selected).filter(function (k) { return state.selected[k]; }).length;
        if (!n) { toast("还没有勾选笔记"); break; }
        openDialog('<h2 class="t-title-m">删除 ' + n + " 篇笔记？</h2>" +
          '<p class="t-meta" style="margin:10px 0 24px">笔记与原文文件会一并删除，此操作不可撤销。</p>' +
          '<div style="display:flex;justify-content:flex-end;gap:12px"><button class="btn btn-outline" data-act="close-dialog">取消</button>' +
          '<button class="btn btn-solid" data-act="delete-yes">删除</button></div>'); break;
      case "delete-yes": closeDialog(); state.selected = {}; toast("已删除（演示稿，不改动任何数据）"); break;
      case "hist-filter": state.histFilter = el.getAttribute("data-v"); render(); break;
      case "hist-reset": state.histQuery = ""; state.histFilter = "all"; render(); break;
      case "hist-menu":
        var hid = el.getAttribute("data-id"), h = HIST.filter(function (x) { return x.id === hid; })[0];
        openDialog('<h2 class="t-title-m">' + esc(h.title) + "</h2>" +
          '<p class="t-meta" style="margin:8px 0 20px">' + h.platform + " · " + h.when + " · " + h.ver + " 个版本</p>" +
          '<div style="display:flex;flex-wrap:wrap;gap:10px">' +
          (h.state === "failed" ? '<button class="btn btn-outline btn-sm" data-act="hist-retry">重试</button>' : "") +
          '<button class="btn btn-outline btn-sm" data-act="hist-rename">重命名</button>' +
          '<button class="btn btn-outline btn-sm" data-act="hist-delete">删除</button>' +
          '<button class="btn btn-outline btn-sm" data-act="close-dialog">关闭</button></div>'); break;
      case "hist-retry": closeDialog(); toast("已重试 · 复用已保留的产物"); break;
      case "hist-rename": closeDialog(); toast("重命名（演示稿不写入数据）"); break;
      case "hist-delete": closeDialog(); toast("删除（演示稿不写入数据）"); break;
      case "set-cat":
        state.cat = el.getAttribute("data-cat");
        var c = D.SETTINGS[state.cat]; state.item = c.list.length ? c.list[0].id : null; render(); break;
      case "set-item": state.item = el.getAttribute("data-item"); render(); break;
      case "prov-enable":
        var pid = el.getAttribute("data-id");
        D.PROVIDERS.forEach(function (p) { if (p.id === pid) p.enabled = !p.enabled; });
        state.dirty++; render(); break;
      case "model-toggle":
        var mp = state.provModels[el.getAttribute("data-id")] || [];
        var mi = +el.getAttribute("data-i");
        if (mp[mi]) mp[mi].on = !mp[mi].on;
        state.dirty++; render(); break;
      case "model-del":
        var dp = state.provModels[el.getAttribute("data-id")] || [];
        dp.splice(+el.getAttribute("data-i"), 1);
        state.dirty++; render(); toast("已删除模型"); break;
      case "model-add":
        var ap = el.getAttribute("data-id");
        var nmv = ($("#newModel") || { value: "" }).value.trim();
        if (!nmv) { toast("先写模型名"); break; }
        (state.provModels[ap] = state.provModels[ap] || []).push({ name: nmv, on: true, ctx: "32K" });
        state.newModel = ""; state.dirty++; render(); toast("已添加模型 · " + nmv); break;
      case "prov-test":
        var tid = el.getAttribute("data-id");
        var prov = D.PROVIDERS.filter(function (p) { return p.id === tid; })[0];
        var okT = !prov.broken && (!!prov.key || prov.id === "ollama");
        state.testResult[tid] = okT
          ? { ok: true, text: "连接成功 · " + ((state.provModels[tid] || [])[0] || {}).name + " 可用（演示稿不真的发请求）" }
          : { ok: false, text: prov.broken ? "地址无效：base_url 只有 https://，请求发不出去。" : "缺少 API Key。" };
        render(); break;
      case "tier-dl":
        var tv = el.getAttribute("data-v"), ts = tierState(tv);
        if (ts) { ts.state = "downloading"; ts.error = ""; }
        render(); toast("开始下载 " + tv + "（演示稿不下载任何文件）");
        setTimeout(function () {
          var s2 = tierState(tv);
          if (s2) { s2.state = "ready"; if (state.page === "set" || state.page === "onboard") render(); }
        }, 2600);
        break;
      case "tier-hidden": state.tierHidden = !state.tierHidden; render(); break;
      case "local-save":
        var dir = ($("#localDir") || { value: state.localDir }).value.trim();
        if (!dir) { toast("先填目录"); break; }
        state.localDir = dir; state.rescan++; state.dirty = 0; render();
        toast("已保存并重新扫描 · 检测到 " + D.LOCAL_DIR.found.filter(function (f) { return f.ok; }).length + " 个可用模型"); break;
      case "local-reset": state.localDir = D.LOCAL_DIR.defaultValue; state.rescan++; render(); toast("已恢复默认目录"); break;
      case "scan-toggle": state.scanOpen = !state.scanOpen; render(); break;
      case "custom-add":
        var cn = ($("#customName") || { value: "" }).value.trim();
        var ct = ($("#customTarget") || { value: "" }).value.trim();
        if (!cn || !ct) { toast("名称和目标都要填"); break; }
        state.customModels.push({
          id: "c" + state.customModels.length + Date.now(), name: cn, target: ct,
          kind: /^[\w.-]+\/[\w.-]+$/.test(ct) ? "HF repo_id" : "本地路径"
        });
        render(); toast("已登记 · " + cn); break;
      case "custom-del":
        var cid = el.getAttribute("data-id");
        state.customModels = state.customModels.filter(function (m) { return m.id !== cid; });
        render(); toast("已删除登记"); break;
      case "proxy-toggle": state.proxy.on = !state.proxy.on; render(); break;
      case "proxy-save":
        var pa = ($("#proxyAddr") || { value: state.proxy.addr }).value.trim();
        state.proxy.addr = pa; state.dirty = 0; render();
        toast("已保存代理 · 当前实际生效：" + (state.proxy.on ? pa : "未启用")); break;
      case "cookie-save":
        var ck = el.getAttribute("data-id");
        var cv = ($("#cookieInput") || { value: "" }).value;
        state.cookie[ck] = "已配置（" + cv.length + " 字符）";
        state.dirty = 0; render(); toast("已保存 Cookie · 重新生成笔记即可生效"); break;
      case "cookie-del":
        delete state.cookie[el.getAttribute("data-id")];
        render(); toast("已删除保存的 Cookie"); break;
      case "cookie-help":
        var ch = el.getAttribute("data-id");
        state.cookieOpen[ch] = !state.cookieOpen[ch]; render(); break;
      case "toggle-enable":
        var on = el.getAttribute("aria-checked") === "true";
        el.setAttribute("aria-checked", String(!on)); break;
      case "delete-item": toast("删除该项（演示稿不写入任何配置）"); break;
      case "save": state.dirty = 0; render(); toast("已保存更改（演示稿，不写入任何配置）"); break;
      case "reset": state.dirty = 0; render(); toast("已撤销未保存的改动"); break;
      case "go-set":
        state.cat = el.getAttribute("data-cat") || "model";
        state.item = el.getAttribute("data-item") || D.SETTINGS[state.cat].list[0].id;
        goPage("set"); break;
      case "retry-sync": state.degraded = false; render(); toast("已重新连接 · 数据已同步"); break;
      case "close-sheet": closeSheet(); break;
      case "close-dialog": closeDialog(); break;
      case "close-palette": closePalette(); break;
      case "pal-go": break;
    }
  });

  $$("[data-sw] button").forEach(function (b) {
    b.addEventListener("click", function () {
      var grp = b.parentNode.getAttribute("data-sw"), v = b.getAttribute("data-v");
      if (grp === "page") goPage(v);
      else if (grp === "mode") { state.mode = v; state.page = "read"; state.mindmap = false; state.threadFirst = true; render(); window.scrollTo(0, 0); }
      else if (grp === "task") { state.taskState = v; state.page = "gen"; render(); }
      else if (grp === "failkey") { state.failKey = v; state.taskState = "failed"; state.page = state.page === "read" ? "read" : "gen"; render(); }
      else if (grp === "libview") { state.libview = v; state.page = "lib"; render(); }
      else if (grp === "src") { state.srcOverride = v; if (state.page !== "read") state.page = "read"; render(); }
      else if (grp === "srcskip") { state.srcSkip = v; state.srcOverride = "skipped"; state.mode = "src"; state.page = "read"; render(); }
      else if (grp === "gpu") { state.gpu = v; if (v !== "missing") { state.gpuDl = ""; state.gpuManual = null; } render(); }
      else if (grp === "gpusrc") { state.gpuSrc = v === "have"; if (!state.gpuSrc && state.gpuDl === "downloading") state.gpuDl = ""; render(); }
      else if (grp === "gpudl") {
        state.gpuDl = v === "none" ? "" : v;
        if (v !== "none" && state.gpu !== "missing") state.gpu = "missing";
        state.gpuPct = v === "downloading" ? 40 : 0;
        clearInterval(gpuTimer);
        if (state.page !== "gen" && state.page !== "set") state.page = "gen";
        render();
      }
    });
  });
  $("#swToggle").addEventListener("click", function () {
    var body = $("#swBody"), open = body.hasAttribute("hidden");
    body.hidden = !open; $("#switcher").setAttribute("data-open", String(open));
    $("#swSign").textContent = open ? "−" : "+"; this.setAttribute("aria-expanded", String(open));
  });
  $("#swNarrow").addEventListener("click", function () { state.narrow = !state.narrow; render(); });
  $("#swNight").addEventListener("click", function () { state.night = !state.night; render(); });
  $("#swDegraded").addEventListener("click", function () { state.degraded = !state.degraded; render(); });
  var swFirst = $("#swFirst");
  if (swFirst) swFirst.addEventListener("click", function () {
    if (onboardSeen()) { clearOnboardSeen(); state.ob.step = 1; state.page = "onboard"; render(); toast("已恢复首启引导 · 下次打开会先显示"); }
    else { markOnboardSeen(); if (state.page === "onboard") state.page = "gen"; render(); toast("已标记看过 · 下次打开直接进生成页"); }
  });
  var swSeenClear = $("#swSeenClear");
  if (swSeenClear) swSeenClear.addEventListener("click", function () { clearOnboardSeen(); render(); toast("已清除标记 · 下次打开会先显示引导页"); });
  var obBtn = $("#swOnboard");
  if (obBtn) obBtn.addEventListener("click", function () { state.ob.step = 1; goPage("onboard"); });
  $("#themeBtn").addEventListener("click", function () { state.night = !state.night; render(); });
  $("#setIcon").addEventListener("click", function () { goPage("set"); });
  $("#cmdBtn").addEventListener("click", function () { openPalette(); });

  function openPalette() {
    state.paletteOpen = true; state.palQuery = "";
    $("#palette").setAttribute("data-open", "true");
    var inp = $("#palInput"); inp.value = ""; renderPalette(); inp.focus();
  }
  function closePalette() { state.paletteOpen = false; $("#palette").setAttribute("data-open", "false"); }

  document.addEventListener("input", function (e) {
    var t = e.target;
    if (t.id === "searchInput") {
      state.keyword = t.value; state.lpage = 1;
      var pos = t.selectionStart; render();
      var inp = $("#searchInput"); if (inp) { inp.focus(); inp.setSelectionRange(pos, pos); }
      return;
    }
    if (t.id === "histInput") {
      state.histQuery = t.value;
      var p2 = t.selectionStart; render();
      var i2 = $("#histInput"); if (i2) { i2.focus(); i2.setSelectionRange(p2, p2); }
      return;
    }
    if (t.id === "trInput") { state.trQuery = t.value; openTranscript(); var i3 = $("#trInput"); if (i3) { i3.focus(); i3.setSelectionRange(t.value.length, t.value.length); } return; }
    if (t.id === "palInput") { state.palQuery = t.value; renderPalette(); return; }
    if (t.id === "newModel") { state.newModel = t.value; return; }
    if (t.id === "obKey") { state.ob.key = t.value; return; }
    if (t.id === "obModel") { state.ob.model = t.value; return; }
    if (t.id === "obBase") { state.ob.base = t.value; return; }
    if (t.id === "dufaInterval") {
      var iv = Math.max(1, Math.min(D.VIDEO.intervalMax, parseInt(t.value, 10) || D.VIDEO.interval));
      state.dufa.videoInterval = iv; return;
    }
    if (t.id === "url") {
      state.genUrl = t.value;
      var hit = D.PLATFORMS.filter(function (p) { return p !== "本地文件" && t.value.toLowerCase().indexOf(p === "哔哩哔哩" ? "bilibili" : p === "小宇宙" ? "xiaoyuzhou" : p.toLowerCase()) >= 0; })[0];
      if (hit && hit !== state.platform) state.genMismatch = hit;
      else state.genMismatch = "";
      return;
    }
    if (t.closest(".set-form") || t.closest(".sheet")) {
      state.dirty++;
      var dt = $(".set-save .t-caption");
      if (dt) dt.textContent = "有 " + state.dirty + " 处未保存的改动";
    }
  });
  document.addEventListener("change", function (e) {
    var t = e.target;
    if (t.id === "platform") { state.platform = t.value; state.genMismatch = ""; render(); }
    else if (t.id === "verSel") { state.verIdx = +t.value; render(); }
    else if (t.id === "dufaModel") { state.dufa.model = t.value; render(); openDufa(); }
    else if (t.id === "dufaEngine") {
      state.dufa.engine = t.value;
      /* 切到在线引擎：档位与设备只对本地 Whisper 生效，自动清空 */
      if (!engineLocal(t.value || state.trans.engine)) { state.dufa.size = ""; state.dufa.device = "auto"; }
      render(); openDufa();
    }
    else if (t.id === "dufaSize") { state.dufa.size = t.value; render(); openDufa(); }
    else if (t.id === "dufaDevice") { state.dufa.device = t.value; openDufa(); }
    else if (t.id === "dufaLang") { state.dufa.lang = t.value; openDufa(); }
    else if (t.id === "dufaGrid") { state.dufa.grid = t.value.split("x").map(Number); openDufa(); }
    else if (t.id === "trEngine") {
      state.trans.engine = t.value;
      if (!engineLocal(t.value)) state.trans.device = "auto";
      state.dirty++; render();
    }
    else if (t.id === "trSize") { state.trans.size = t.value; state.dirty++; render(); }
    else if (t.id === "trDevice") { state.trans.device = t.value; state.dirty++; render(); }
    else if (t.id === "trLang") { state.trans.lang = t.value; state.dirty++; render(); }
    else if (t.id === "lplatform") { state.lplatform = t.value; state.lpage = 1; render(); }
    else if (t.id === "ltype") { state.ltype = t.value; state.lpage = 1; render(); }
    else if (t.id === "ldepth") { state.ldepth = t.value; state.lpage = 1; render(); }
    else if (t.id === "lrange") { state.lrange = t.value; state.lpage = 1; render(); }
    else if (t.id === "ltag") { state.ltag = t.value; state.lpage = 1; render(); }
    else if (t.id === "lcol") { state.lcol = t.value; state.lpage = 1; render(); }
    else if (t.id === "lsort") { state.sort = t.value; state.lpage = 1; render(); }
  });
  document.addEventListener("keydown", function (e) {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); openPalette(); return; }
    if (e.key === "Escape") { closeSheet(); closeDialog(); closePalette();
      state.exportOpen = false; state.moreOpen = false; syncPops(); }
    if (e.key === "Enter" && e.target.id === "palInput") {
      var first = $("#palList .pal-row"); if (first) first.click();
    }
    if (e.key === "Enter" && e.target.id === "url") { toast("已提交 · 解析链接"); }
  });
  var scrollT = null;
  window.addEventListener("scroll", function () {
    if (state.page !== "read") return;
    clearTimeout(scrollT); scrollT = setTimeout(function () { updateProgress(false); }, 30);
  });
  window.addEventListener("resize", function () { setTimeout(function () { if (state.page === "read") updateProgress(false); }, 80); });
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(function () { if (state.page === "read") updateProgress(false); });

  /* ---------------- 启动：支持直达链接 ---------------- */
  (function () {
    var h = (location.hash || "").replace("#", "").split("/");
    if (["gen", "lib", "set", "read", "onboard"].indexOf(h[0]) >= 0) state.page = h[0];
    else state.page = onboardSeen() ? "gen" : "onboard"; /* 无直达链接：首次打开先配好 */
    if (["note", "compare", "src", "fail"].indexOf(h[1]) >= 0) { state.mode = h[1]; state.page = "read"; }
    if (h[1] === "list" || h[1] === "card") { state.libview = h[1]; state.page = "lib"; }
    if (h.indexOf("narrow") >= 0) state.narrow = true;
    if (h.indexOf("night") >= 0) state.night = true;
    render();
  })();
})();
