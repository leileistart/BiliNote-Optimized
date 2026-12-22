/* 书童 Pageboy · 界面确认稿 v2 · 交互脚本
   仅用于界面评审：假数据、无网络请求、不接后端、不改运行时标识。
   优先级：功能完整 > 交互顺畅 > 视觉统一。 */
(function () {
  "use strict";
  var D = window.PB_DATA, EP = D.EP;

  /* ---------------- 状态 ---------------- */
  var state = {
    page: "gen", mode: "note", mindmap: false, docId: "ep1", verIdx: 0,
    exportOpen: false, moreOpen: false, doneBar: false, readPct: 62, threadFirst: true, _readPx: 0,
    srcOverride: "ok",
    /* 生成页 */
    platform: "小宇宙", genUrl: "https://www.xiaoyuzhoufm.com/episode/6a1f……",
    genHint: "", genMismatch: "", genUpload: "", deviceOpen: false, logOpen: false,
    taskState: "idle", failKey: "model", progress: 46,
    dufa: { model: 0, type: "general", depth: "standard", formats: { toc: true, summary: true, link: true, screenshot: false }, video: false, extras: "" },
    histQuery: "", histFilter: "all",
    /* 笔记库 */
    libview: "card", keyword: "", filter: "all", lplatform: "all", ltype: "all", ldepth: "all",
    lrange: "all", sort: "new", batch: false, selected: {}, lpage: 1,
    /* 设置 */
    cat: "model", item: "deepseek", dirty: 0,
    /* 全局 */
    night: false, narrow: false, degraded: false, paletteOpen: false, palQuery: "",
    trQuery: "", chatOpen: false
  };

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
  function deviceStrip() {
    var d = D.DEVICE;
    var head = '<div class="device"><span class="tone"></span>' +
      "<span>本次使用：<b>" + d.label + "</b></span>" +
      '<span class="t-caption">' + d.reason + "</span>" +
      '<span class="why"><button class="btn btn-quiet btn-sm" data-act="device-toggle" aria-expanded="' + state.deviceOpen + '">' +
      (state.deviceOpen ? "收起" : "为什么") + "</button></span></div>";
    if (!state.deviceOpen) return head;
    return head + '<div class="device-body"><p>' + d.reason + "</p>" +
      '<div class="kv">' + d.detail.map(function (x) { return '<span class="t-caption">' + x + "</span>"; }).join("") + "</div>" +
      (d.missing.length ? '<p class="t-caption">缺少运行库：' + d.missing.join("、") + "</p>" : "") +
      '<p class="t-caption">已检查的目录：</p><ul class="paths">' +
      d.checked.map(function (p) { return "<li>" + p + "</li>"; }).join("") + "</ul>" +
      '<div style="display:flex;gap:12px;margin-top:12px"><button class="btn btn-outline btn-sm" data-act="device-recheck">重新检测</button>' +
      '<a class="link-quiet t-caption" data-act="go-set" data-cat="trans">打开「音频转写配置」</a></div></div>';
  }

  function genInput() {
    var busy = state.taskState === "running" || state.taskState === "stalled";
    /* 全页只有「开始读」这一个实心按钮 */
    var h = '<div class="paper-input">' +
      '<select id="platform" aria-label="平台">' + D.PLATFORMS.map(function (p) {
        return "<option" + (p === state.platform ? " selected" : "") + ">" + p + "</option>";
      }).join("") + "</select>" +
      '<span class="vline"></span>' +
      '<input id="url" aria-label="链接" placeholder="粘贴视频、图文、播客链接，或整段分享文案" value="' + esc(state.genUrl) + '">' +
      '<button class="btn btn-solid" data-act="start"' + (busy ? " disabled" : "") + ">" +
      (busy ? "正在读…" : "开始读") + "</button></div>";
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
    /* 读法一行：风格、模型、格式三个胶囊 + 「改」；深度在抽屉里 */
    return '<div class="dufa-row">' +
      '<span class="pill" data-act="dufa">风格 <b>' + type.label + "</b></span>" +
      '<span class="pill" data-act="dufa">模型 <b>' + D.MODELS[d.model].replace("（默认）", "") + "</b></span>" +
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
      '<p class="t-caption" style="margin-top:18px">失败任务可以只重试失败的那一步，已保留的产物会复用。</p>');
  }

  function pageGen() {
    return '<div class="gen-wrap">' +
      '<p class="eyebrow">' + EP.dur + " → " + fmt(EP.chars) + " 字 · 原文 " + EP.srcParas + " 段</p>" +
      '<h1 class="gen-lede">把链接放这儿。剩下的我来。</h1>' +
      '<p class="gen-sub">书童把音视频读成两份文本：笔记，和去口水的书面原文。转写只在需要核对时才露脸。</p>' +
      deviceStrip() + genInput() + dufaPills() +
      '<div class="section-head"><h2>正在整理</h2><span class="t-micro">状态与成果分开：任务不进笔记库</span></div>' +
      taskCard() +
      '<div class="section-head"><h2>最近整理完的</h2><span class="t-micro">按整理完的时间排</span></div>' +
      recentGrid() +
      '<div class="recent-foot"><a class="link-quiet t-meta" data-go="lib">全部 ' + D.LIB.length + " 篇 →</a></div>" +
      "</div>";
  }

  /* ---------------- 2 · 阅读页 ---------------- */
  function readHead() {
    var doc = curDoc(), v = D.VERSIONS[state.verIdx];
    var modes = [["note", "笔记"], ["src", "原文"], ["compare", "对照"]];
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
        return '<button data-act="mode" data-v="' + m[0] + '" aria-pressed="' + (state.mode === m[0] && !state.mindmap) + '"' +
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
      "</div>";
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
    return '<div class="read-single">' + zhuFill() + '<p class="read-label">' + noteLabel() + "</p>" +
      verNote() + '<div class="note-body" id="noteBody">' + noteBody() + "</div>" +
      '<div class="rail-foot"><span class="t-caption">转写默认不露脸</span>' +
      '<span class="t-caption">需要核对时到「更多 → 查看转写」</span></div></div>';
  }
  function srcPane(inCompare) {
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
    if (state.mode === "compare") {
      if (!srcAvailable()) {
        return head + '<div class="page-read">' + notePane() + srcNotice() + "</div>";
      }
      return head + '<div class="page-read"><div class="read-compare"><div class="cmp-note">' +
        zhuFill() + '<p class="read-label">' + noteLabel() + "</p>" +
        '<div class="note-body" id="noteBody">' + noteBody() + "</div></div>" + srcPane(true) + "</div></div>";
    }
    if (state.mode === "src") return head + '<div class="page-read">' + srcPane(false) + "</div>";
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
  function libCard(it) {
    var sel = state.batch && state.selected[it.id];
    var last = it.last > 0 && !state.batch;
    return '<div class="lib-card" data-go="read" data-id="' + it.id + '">' +
      (last ? '<span class="zhu-tick"></span>' : "") +
      (state.batch ? '<span class="check" data-act="select" data-id="' + it.id + '" aria-checked="' + !!sel + '" role="checkbox"></span>' : "") +
      thumb(it) +
      '<div class="recent-body"><div class="tt">' + it.t + "</div>" +
      '<div class="st num">' + cardStat(it) + "</div>" + tagRow(it) + srcChip(it) +
      '<div class="last">' + (it.last ? "上次读到 " + it.last + "%" : it.d) +
      " · " + SRC_LABEL[it.srcState] + "</div></div></div>";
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
      '<span class="s">' + it.platform + " · " + it.d + " · " + SRC_LABEL[it.srcState] + "</span>" +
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
      state.ltype !== "all" || state.ldepth !== "all" || state.lrange !== "all";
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

    return '<div class="lib-head"><div><h1>笔记库</h1>' +
      '<p class="stat">' + D.LIB.length + " 篇 · 总时长 " + Math.floor(totalSec / 3600) + " 小时 " +
      Math.round((totalSec % 3600) / 60) + " 分 · 共 " + fmt(totalChars) + " 字 · " +
      D.LIB.filter(function (x) { return x.unread; }).length + " 篇未读</p></div>" +
      '<button class="btn btn-outline" data-act="batch">' + (state.batch ? "退出批量" : "批量管理") + "</button></div>" +
      '<div class="lib-tools">' +
      '<div class="search"><span class="t-caption">⌕</span><input id="searchInput" placeholder="搜标题、来源、标签…" value="' + esc(state.keyword) + '" aria-label="搜索笔记库"></div>' +
      sel("lplatform", platforms, state.lplatform) + sel("ltype", types, state.ltype) + sel("ldepth", depths, state.ldepth) +
      sel("lrange", [["all", "全部时间"], ["today", "今天"], ["7d", "近 7 天"], ["30d", "近 30 天"]], state.lrange) +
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
        '<span class="nm">' + it.nm + '</span><span class="sub">' + it.sub + "</span></button>";
    }).join("");
    var form;
    if (cat.about) {
      form = '<div class="form-top"><div><h2>关于</h2><p class="t-caption">' + cat.sub + "</p></div></div>" +
        [["版本", "1.0.0"], ["许可", "SIL OFL 1.1（字体）· 项目许可见 LICENSE"], ["仓库", "leileistart/BiliNote-Optimized"],
         ["署名", "书童 Pageboy"], ["问题与建议", "GitHub Issues"]].map(function (r) {
          return '<div class="about-row"><b>' + r[0] + "</b><span>" + r[1] + "</span></div>";
        }).join("");
    } else {
      form = '<div class="form-top"><div><h2>' + item.nm + '</h2><p class="t-caption">' + cat.sub + "</p></div>" +
        '<span class="t-micro">共 ' + cat.list.length + " 项</span></div>" +
        '<div class="form-grid">' + item.fields.map(fieldRow).join("") + "</div>" +
        '<div class="key-note">书童不在前端保存任何密钥，也不通过环境变量注入。团队版请在管理端配置后统一下发。</div>' +
        '<div style="display:flex;align-items:center;gap:14px;margin-top:var(--field)">' +
        '<button class="switch" data-act="toggle-enable" aria-checked="true" aria-label="启用"><i></i></button>' +
        '<span class="t-caption">启用该项</span>' +
        '<a class="link-quiet t-caption" style="margin-left:auto" data-act="delete-item">删除该供应商</a></div>';
      if (state.cat === "knowledge") {
        form += '<div class="sub-head">最近导出</div><table class="rec-table"><thead><tr><th>时间</th><th>笔记</th><th>内容</th><th>结果</th></tr></thead><tbody>' +
          D.EXPORTS.map(function (r) {
            return "<tr><td>" + r[0] + "</td><td>" + r[1] + "</td><td>" + r[2] + "</td><td>" + r[3] + "</td></tr>";
          }).join("") + "</tbody></table>";
      }
    }
    return '<div class="lib-head"><div><h1>设置</h1><p class="stat">配置只存在这台机器上。</p></div></div>' +
      '<div class="set-wrap"><div class="set-cats"><div class="cat-title">设置</div>' +
      '<div class="cat-note">配置只存在这台机器上。</div>' + cats + "</div>" +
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

  function openDufa() {
    var d = state.dufa;
    var types = D.STYLE_TYPES.map(function (t) {
      return '<button class="choice" data-act="dufa-type" data-v="' + t.v + '" aria-pressed="' + (d.type === t.v) + '">' +
        '<span class="nm">' + t.label + (t.primary ? "" : '<span class="bd">更多</span>') + "</span>" +
        '<span class="ds">' + t.desc + "</span></button>";
    }).join("");
    var depths = D.DEPTHS.map(function (t) {
      return '<button class="choice" data-act="dufa-depth" data-v="' + t.v + '" aria-pressed="' + (d.depth === t.v) + '">' +
        '<span class="nm">' + t.label + '</span><span class="ds">' + t.range + "</span></button>";
    }).join("");
    var fmts = D.FORMATS.map(function (f) {
      var off = (state.platform === "本地文件" && f.v === "link") || (state.platform === "小宇宙" && f.v === "screenshot");
      return '<button class="opt" data-act="dufa-format" data-v="' + f.v + '" aria-checked="' + !!d.formats[f.v] + '"' +
        (off ? ' aria-disabled="true"' : "") + ">" + f.label + "</button>";
    }).join("");
    var reasons = [];
    if (state.platform === "本地文件") reasons.push("「原片跳转」本地文件没有原片链接");
    if (state.platform === "小宇宙") reasons.push("「原片截图」纯音频没有画面可截图");
    openSheet(sheetHead("读法", "只影响笔记，不动原文；默认值已经够用") +
      '<div class="sub-head">模型</div>' +
      '<div class="field"><select id="dufaModel" aria-label="模型">' + D.MODELS.map(function (m, i) {
        return "<option" + (i === d.model ? " selected" : "") + ">" + m + "</option>";
      }).join("") + "</select></div>" +
      '<div class="sub-head">笔记类型</div><div class="choice-grid">' + types + "</div>" +
      '<div class="sub-head">笔记深度</div><div class="choice-grid three">' + depths + "</div>" +
      '<div class="sub-head">笔记内容</div><div class="opt-row">' + fmts + "</div>" +
      (reasons.length ? '<ul class="reason-list">' + reasons.map(function (r) { return "<li>" + r + "</li>"; }).join("") + "</ul>" : "") +
      '<div class="sub-head">转写策略（跟随全局，可单任务覆盖）</div>' +
      '<div class="form-grid">' + D.TRANSCRIBE.map(function (t) {
        return '<div class="field"><label>' + t[0] + '</label><input type="text" value="' + t[1] + '" aria-label="' + t[0] + '"></div>';
      }).join("") + "</div>" +
      '<div class="sub-head">备注</div>' +
      '<div class="field"><input type="text" value="' + esc(d.extras) + '" placeholder="会追加到 Prompt 末尾" aria-label="备注"></div>' +
      '<p class="t-caption" style="margin-top:18px">参数不铺开在首屏；改完这里，生成页的胶囊会同步。</p>');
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
      : state.page === "lib" ? pageLib() : pageSet();
    renderDegraded();
    renderTaskbar();
    document.documentElement.setAttribute("data-theme", state.night ? "night" : "day");
    document.body.classList.toggle("is-narrow", state.narrow);
    $$("#nav a").forEach(function (a) {
      var active = state.page === "read" ? "lib" : state.page;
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
      libview: state.libview, src: state.srcOverride };
    $$("[data-sw]").forEach(function (g) {
      var k = g.getAttribute("data-sw");
      $$("button", g).forEach(function (b) { b.setAttribute("aria-pressed", String(b.getAttribute("data-v") === map[k])); });
    });
    $("#swNarrow").setAttribute("aria-checked", String(state.narrow));
    $("#swNight").setAttribute("aria-checked", String(state.night));
    $("#swDegraded").setAttribute("aria-checked", String(state.degraded));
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
        if (state.taskState === "done") { state.taskState = "running"; state.progress = 8; render(); toast("已提交 · 解析链接"); }
        else { state.taskState = "running"; render(); toast("已提交 · 解析链接"); }
        break;
      case "device-toggle": state.deviceOpen = !state.deviceOpen; render(); break;
      case "device-recheck": toast("已重新检测 · GPU 加速可用"); break;
      case "clear-upload": state.genUpload = ""; render(); break;
      case "fix-platform": state.platform = state.genMismatch; state.genMismatch = ""; render(); toast("平台已更正"); break;
      case "dufa": openDufa(); break;
      case "dufa-type": state.dufa.type = el.getAttribute("data-v"); openDufa(); break;
      case "dufa-depth": state.dufa.depth = el.getAttribute("data-v"); openDufa(); break;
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
        if (state.failKey === "model") { state.cat = "trans"; state.item = "fw"; goPage("set"); }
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
      case "export-note": state.exportOpen = false; render(); toast("导出笔记 · " + EP.title + "-笔记.md"); break;
      case "export-src": state.exportOpen = false; render(); toast("导出原文 · " + EP.title + "-原文.md"); break;
      case "export-vault": state.exportOpen = false; render(); toast("已加入知识库 · 笔记 + 原文"); break;
      case "export-dir": state.exportOpen = false; state.moreOpen = false; render(); openResultDir(); break;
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
        state.ldepth = "all"; state.lrange = "all"; state.lpage = 1; render(); break;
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
      case "batch-tag": toast("批量加标签（演示稿不写入数据）"); break;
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
      case "toggle-enable":
        var on = el.getAttribute("aria-checked") === "true";
        el.setAttribute("aria-checked", String(!on)); break;
      case "delete-item": toast("删除该项（演示稿不写入任何配置）"); break;
      case "save": state.dirty = 0; render(); toast("已保存更改（演示稿，不写入任何配置）"); break;
      case "reset": state.dirty = 0; render(); toast("已撤销未保存的改动"); break;
      case "go-set": state.cat = el.getAttribute("data-cat") || "model"; state.item = D.SETTINGS[state.cat].list[0].id; goPage("set"); break;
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
    else if (t.id === "dufaModel") { state.dufa.model = t.selectedIndex; render(); }
    else if (t.id === "lplatform") { state.lplatform = t.value; state.lpage = 1; render(); }
    else if (t.id === "ltype") { state.ltype = t.value; state.lpage = 1; render(); }
    else if (t.id === "ldepth") { state.ldepth = t.value; state.lpage = 1; render(); }
    else if (t.id === "lrange") { state.lrange = t.value; state.lpage = 1; render(); }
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
    if (["gen", "lib", "set", "read"].indexOf(h[0]) >= 0) state.page = h[0];
    if (["note", "compare", "src", "fail"].indexOf(h[1]) >= 0) { state.mode = h[1]; state.page = "read"; }
    if (h[1] === "list" || h[1] === "card") { state.libview = h[1]; state.page = "lib"; }
    if (h.indexOf("narrow") >= 0) state.narrow = true;
    if (h.indexOf("night") >= 0) state.night = true;
    render();
  })();
})();
