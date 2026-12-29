"""手机投递接口与投递页。

接口（前缀 /api）：
  POST   /api/capture/token      生成 / 轮换投递令牌，明文只返回这一次
  GET    /api/capture/token      令牌状态（是否存在、创建时间、最近使用）
  DELETE /api/capture/token      作废令牌
  GET    /api/capture/info       设置页 / 投递页需要的运行信息（开关、局域网地址、选项、最近记录）
  PUT    /api/capture/settings   手机投递总开关
  GET    /api/capture/recent     最近投递记录（带令牌时顺带校验令牌是否还有效）
  POST   /api/capture            投递一条视频链接（Authorization: Bearer <token>）

页面（无前缀）：
  GET /capture                   移动优先投递页，不依赖前端框架、不需要登录

约定：投递接口面向脚本 / 手机浏览器，错误用真实 HTTP 状态码
（400 / 401 / 403 / 413 / 429 / 500），响应体仍是项目统一的 {code,msg,data}。
"""

import json
import os
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db.engine import get_db
from app.services import capture_service
from app.services.capture_service import CaptureError
from app.services.capture_token import issue_token, revoke_token, token_state, verify_token
from app.utils import lan_guard
from app.utils import lan_address
from app.utils.logger import get_logger
from app.utils.response import ResponseWrapper as R

logger = get_logger(__name__)

router = APIRouter(prefix="/capture", tags=["capture"])
page_router = APIRouter(tags=["capture"])

DEFAULT_MAX_BODY_BYTES = 16 * 1024
BODY_LIMIT_PATH_PREFIX = "/api/capture"


def max_body_bytes() -> int:
    try:
        return max(1024, int(os.getenv("CAPTURE_MAX_BODY_BYTES", str(DEFAULT_MAX_BODY_BYTES))))
    except (TypeError, ValueError):
        return DEFAULT_MAX_BODY_BYTES


class CaptureRequest(BaseModel):
    url: str = Field(min_length=8, max_length=2048, description="视频链接")
    note: Optional[str] = Field(default=None, max_length=200, description="可选备注")
    # 笔记类型 / 深度：不传时按「通用 + 标准」处理
    note_style_type: Optional[str] = Field(default=None, max_length=32, description="笔记类型")
    note_depth: Optional[str] = Field(default=None, max_length=32, description="笔记深度")


class CaptureSettings(BaseModel):
    enabled: bool = Field(description="是否开启手机投递")


def _error(status_code: int, msg: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"code": status_code, "msg": msg, "data": None},
    )


def _extract_token(request: Request) -> str:
    """优先 Authorization: Bearer，其次 ?token=（访问日志由 log_redaction 脱敏）。"""
    header = request.headers.get("authorization") or ""
    if header.lower().startswith("bearer "):
        return header[7:].strip()
    query_token = request.query_params.get("token")
    if query_token:
        return query_token.strip()
    return ""


def _server_port(request: Request) -> int:
    try:
        if request.url.port:
            return int(request.url.port)
    except (TypeError, ValueError):
        pass
    try:
        return int(os.getenv("BACKEND_PORT", "8483"))
    except (TypeError, ValueError):
        return 8483


class CaptureBodyLimitMiddleware:
    """给 /api/capture 挂一个请求体大小闸门。

    用纯 ASGI 中间件而不是路由内判断：Content-Length 超限时直接回 413，
    不必先把整个 body 读进内存。没有 Content-Length 的 chunked 请求
    依赖字段本身的长度上限（url 2048 / note 200）。
    """

    def __init__(self, app, max_bytes: Optional[int] = None):
        self.app = app
        self.max_bytes = max_bytes or max_body_bytes()

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http" or not str(scope.get("path", "")).startswith(
            BODY_LIMIT_PATH_PREFIX
        ):
            await self.app(scope, receive, send)
            return

        for name, value in scope.get("headers") or []:
            if name != b"content-length":
                continue
            try:
                size = int(value)
            except (TypeError, ValueError):
                size = 0
            if size > self.max_bytes:
                await self._too_large(send)
                return
            break

        await self.app(scope, receive, send)

    async def _too_large(self, send) -> None:
        body = json.dumps(
            {"code": 413, "msg": f"请求体过大，最多 {self.max_bytes} 字节", "data": None},
            ensure_ascii=False,
        ).encode("utf-8")
        await send(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": [
                    (b"content-type", b"application/json; charset=utf-8"),
                    (b"content-length", str(len(body)).encode("ascii")),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})


# ---------------- 令牌 ----------------


@router.post("/token")
def create_capture_token(db: Session = Depends(get_db)):
    """生成或轮换投递令牌；明文只在本次响应里出现。"""
    try:
        data = issue_token(db=db)
    except Exception as e:
        logger.error(f"生成手机投递令牌失败：{e}", exc_info=True)
        return R.error(msg=f"生成投递令牌失败：{e}")
    return R.success(data=data, msg="投递令牌已生成，请立即保存，页面刷新后不再显示")


@router.get("/token")
def get_capture_token(db: Session = Depends(get_db)):
    """令牌状态：不返回明文，也不返回哈希。"""
    try:
        data = token_state(db=db)
    except Exception as e:
        logger.error(f"读取手机投递令牌状态失败：{e}", exc_info=True)
        return R.error(msg=f"读取投递令牌失败：{e}")
    return R.success(data=data)


@router.delete("/token")
def delete_capture_token(db: Session = Depends(get_db)):
    try:
        removed = revoke_token(db=db)
    except Exception as e:
        logger.error(f"作废手机投递令牌失败：{e}", exc_info=True)
        return R.error(msg=f"作废投递令牌失败：{e}")
    return R.success(data={"revoked": removed}, msg="投递令牌已作废" if removed else "当前没有可用令牌")


# ---------------- 设置与运行信息 ----------------


@router.get("/info")
def capture_info(request: Request, db: Session = Depends(get_db), refresh: bool = Query(False)):
    """设置页 / 投递页共用：开关、局域网地址、笔记类型深度选项、最近投递。"""
    try:
        server = lan_address.server_info(port=_server_port(request), use_cache=not refresh)
    except Exception as e:
        logger.warning(f"探测局域网地址失败（不影响投递）：{e}")
        server = {
            "host": os.getenv("BACKEND_HOST", "0.0.0.0"),
            "port": _server_port(request),
            "page_path": lan_address.CAPTURE_PAGE_PATH,
            "loopback_only": False,
            "addresses": [],
            "primary_url": None,
            "hint": "没有探测到局域网 IP：请确认电脑已连接 Wi-Fi 或网线。",
        }

    try:
        token = token_state(db=db)
    except Exception as e:
        logger.error(f"读取手机投递令牌状态失败：{e}", exc_info=True)
        token = {"exists": False, "expired": False}

    # recent（最近投递，含标题与链接）是隐私数据：
    #   - 本机回环（桌面设置页）→ 直接返回；
    #   - 局域网来源（手机投递页）→ 必须携带有效令牌，否则不带 recent。
    # 手机页本就在无令牌时只展示空列表，因此对它没有 UX 影响。
    client_host = getattr(getattr(request, "client", None), "host", None)
    recent: list = []
    if lan_guard.is_loopback_host(client_host):
        try:
            recent = capture_service.list_recent(limit=8)
        except Exception as e:
            logger.warning(f"读取最近投递记录失败：{e}")
            recent = []
    else:
        candidate_token = _extract_token(request)
        if candidate_token:
            try:
                if verify_token(candidate_token, db=db, touch=False):
                    recent = capture_service.list_recent(limit=8)
            except Exception as e:
                logger.warning(f"读取最近投递记录失败（令牌校验异常）：{e}")
                recent = []

    options = capture_service.note_style_options()
    return R.success(
        data={
            "enabled": capture_service.is_enabled(),
            "token": token,
            "server": server,
            "note_style_types": options["types"],
            "note_depths": options["depths"],
            "platforms": capture_service.PLATFORM_LABELS,
            "recent": recent,
            "lan_only": capture_service.lan_only_enabled(),
        }
    )


@router.put("/settings")
def update_capture_settings(data: CaptureSettings):
    try:
        enabled = capture_service.set_enabled(bool(data.enabled))
    except Exception as e:
        logger.error(f"保存手机投递开关失败：{e}", exc_info=True)
        return R.error(msg=f"保存开关失败：{e}")
    return R.success(data={"enabled": enabled}, msg="手机投递已开启" if enabled else "手机投递已关闭")


@router.get("/recent")
def capture_recent(
    request: Request,
    limit: int = Query(10, ge=1, le=50),
    db: Session = Depends(get_db),
):
    """最近投递记录。

    手机端会带上自己的令牌：令牌已失效时返回 401，页面据此提示重新扫码，
    而不是让用户提交后才发现。无令牌一律 401：投递记录含标题与链接，
    属于用户隐私，不能对局域网内的任意设备可见（LAN_GUARD 之外的第二道锁）。
    """
    token = _extract_token(request)
    if not token:
        return _error(401, "缺少投递令牌，请重新扫码或检查手机端令牌")
    try:
        if not verify_token(token, db=db, touch=False):
            return _error(401, "投递令牌无效或已过期")
    except Exception as e:
        logger.error(f"校验手机投递令牌失败：{e}", exc_info=True)
        return _error(500, "校验投递令牌失败")
    try:
        items = capture_service.list_recent(limit=limit)
    except Exception as e:
        logger.error(f"读取最近投递记录失败：{e}", exc_info=True)
        return _error(500, f"读取最近投递失败：{e}")
    return R.success(data={"items": items})


# ---------------- 投递 ----------------


def _client_key(request: Request) -> str:
    client = getattr(request, "client", None)
    return f"ip:{getattr(client, 'host', 'unknown')}"


@router.post("")
def create_capture(
    data: CaptureRequest,
    background_tasks: BackgroundTasks,
    request: Request,
    db: Session = Depends(get_db),
):
    # 1) 总开关：关掉后连令牌都不用看，直接给明确提示
    try:
        enabled = capture_service.is_enabled()
    except Exception:
        enabled = True
    if not enabled:
        return _error(403, "手机投递已被关闭，请在电脑端「设置 → 手机投递」里打开开关")

    # 2) 只允许局域网来源，避免入口默认暴露到公网
    client = getattr(request, "client", None)
    client_host = getattr(client, "host", None)
    if not capture_service.is_lan_client(client_host):
        logger.warning(f"拒绝来自非局域网地址的手机投递 (client={client_host})")
        return _error(403, "手机投递仅支持局域网访问：请让手机与电脑连同一个 Wi-Fi 后重试")

    # 3) 限流：先于令牌校验，避免用错误令牌暴力试探
    capture_service.capture_limiter.limit = capture_service.rate_limit()
    allowed, retry_after = capture_service.capture_limiter.allow(_client_key(request))
    if not allowed:
        response = _error(429, f"投递太频繁，请 {retry_after} 秒后再试")
        response.headers["Retry-After"] = str(retry_after)
        return response

    # 4) 令牌：Authorization: Bearer 优先，其次 ?token=
    token = _extract_token(request)
    if not token:
        return _error(401, "缺少投递令牌，请使用 Authorization: Bearer <token> 或 ?token=<token>")
    try:
        valid = verify_token(token, db=db)
    except Exception as e:
        logger.error(f"校验手机投递令牌失败：{e}", exc_info=True)
        return _error(500, "校验投递令牌失败")
    if not valid:
        return _error(401, "投递令牌无效或已过期")

    # 5) 复用现有任务队列
    try:
        payload = capture_service.enqueue_capture(
            background_tasks,
            data.url,
            note=data.note,
            db=db,
            note_style_type=data.note_style_type,
            note_depth=data.note_depth,
        )
    except CaptureError as e:
        return _error(400, str(e))
    except Exception as e:
        logger.error(f"手机投递入队失败 (url={data.url})：{e}", exc_info=True)
        return _error(500, f"投递失败：{e}")

    if payload.get("deduped"):
        msg = "该视频已有进行中的任务，已复用"
    elif payload.get("previous_task"):
        msg = "已重新加入队列"
    else:
        msg = "已入队"
    return R.success(data=payload, msg=msg)


# ---------------- 投递页 ----------------


_CAPTURE_PAGE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover" />
<meta name="theme-color" content="#f5f6f8" />
<title>书童手机投递</title>
<style>
  * { box-sizing: border-box; -webkit-tap-highlight-color: transparent; }
  body {
    margin: 0; padding: 16px 14px calc(28px + env(safe-area-inset-bottom));
    font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif;
    background: #f5f6f8; color: #1f2328; font-size: 15px; line-height: 1.5;
  }
  h1 { font-size: 19px; margin: 2px 0 2px; }
  .sub { font-size: 12.5px; color: #6b7280; margin: 0 0 14px; }
  .card {
    background: #fff; border-radius: 14px; padding: 14px;
    box-shadow: 0 1px 3px rgba(0,0,0,.07); margin-bottom: 12px;
  }
  .card h2 { font-size: 14px; margin: 0 0 10px; color: #374151; font-weight: 600; }
  label { display: block; font-size: 13px; color: #4b5563; margin: 12px 0 6px; }
  label.first { margin-top: 0; }
  input, select, textarea {
    width: 100%; font-size: 16px; padding: 11px 12px; border: 1px solid #d1d5db;
    border-radius: 10px; background: #fafafa; color: #1f2328; appearance: none;
  }
  select { background-image: none; }
  input:focus, select:focus, textarea:focus { outline: none; border-color: #2563eb; background: #fff; }
  .row { display: flex; gap: 10px; }
  .row > div { flex: 1; min-width: 0; }
  button {
    width: 100%; padding: 14px; font-size: 16px; font-weight: 600;
    color: #fff; background: #2563eb; border: 0; border-radius: 10px; margin-top: 16px;
  }
  button:disabled { background: #93b4f5; }
  button.ghost {
    background: #fff; color: #2563eb; border: 1px solid #bfd3f8; font-weight: 500;
    padding: 10px; font-size: 14px; margin-top: 8px;
  }
  .banner { font-size: 13px; border-radius: 10px; padding: 10px 12px; margin-bottom: 12px; line-height: 1.55; }
  .banner.warn { background: #fff7e6; color: #92400e; border: 1px solid #fde68a; }
  .banner.err { background: #fef2f2; color: #b91c1c; border: 1px solid #fecaca; }
  .banner.ok { background: #ecfdf5; color: #047857; border: 1px solid #a7f3d0; }
  .banner.info { background: #eff6ff; color: #1d4ed8; border: 1px solid #bfdbfe; }
  #result { margin-top: 14px; font-size: 14px; line-height: 1.6; word-break: break-word; }
  .item { padding: 10px 0; border-bottom: 1px solid #f0f1f3; font-size: 13.5px; }
  .item:last-child { border-bottom: 0; }
  .item .t { color: #111827; font-weight: 500; word-break: break-all; }
  .item .m { color: #6b7280; font-size: 12.5px; margin-top: 3px; }
  .tag { display: inline-block; font-size: 11.5px; padding: 1px 7px; border-radius: 999px; background: #eef2ff; color: #4338ca; margin-right: 6px; }
  .tag.ok { background: #ecfdf5; color: #047857; }
  .tag.bad { background: #fef2f2; color: #b91c1c; }
  .tag.run { background: #eff6ff; color: #1d4ed8; }
  .muted { color: #9ca3af; font-size: 13px; }
  a { color: #2563eb; }
  .hidden { display: none !important; }
  .hint { font-size: 12.5px; color: #6b7280; margin-top: 8px; line-height: 1.6; }
</style>
</head>
<body>
  <h1>书童手机投递</h1>
  <p class="sub">贴入 __PLATFORM_TEXT__ 链接，电脑上会自动开始生成笔记。</p>

  <div id="banners"></div>

  <div class="card" id="pair-card">
    <h2>投递令牌</h2>
    <div id="pair-state" class="muted">正在检查令牌…</div>
    <div id="pair-form" class="hidden">
      <label class="first" for="token">粘贴电脑上生成的令牌</label>
      <input id="token" type="password" autocomplete="off" placeholder="以 blc_ 开头的令牌" />
      <button class="ghost" id="save-token" type="button">保存令牌</button>
      <div class="hint">令牌在电脑端「设置 → 手机投递」里生成；用带令牌的二维码扫码可以自动填好。</div>
    </div>
    <button class="ghost hidden" id="toggle-pair" type="button">更换令牌</button>
  </div>

  <form class="card" id="capture-form">
    <h2>投递链接</h2>
    <label class="first" for="url">视频链接</label>
    <input id="url" name="url" type="url" inputmode="url" autocomplete="off" placeholder="https://" required />
    <div class="row">
      <div>
        <label for="note-style">笔记类型</label>
        <select id="note-style">__NOTE_TYPE_OPTIONS__</select>
      </div>
      <div>
        <label for="note-depth">详细程度</label>
        <select id="note-depth">__NOTE_DEPTH_OPTIONS__</select>
      </div>
    </div>
    <label for="note">备注（可选）</label>
    <input id="note" name="note" type="text" autocomplete="off" placeholder="例如：地铁上看到的" maxlength="200" />
    <button id="submit" type="submit">投递</button>
  </form>

  <div id="result"></div>

  <div class="card">
    <h2>最近投递</h2>
    <div id="recent" class="muted">加载中…</div>
  </div>

  <div class="card">
    <h2>我提交过的</h2>
    <div id="history" class="muted">还没有提交记录</div>
  </div>

  <div class="card">
    <h2>连不上？照着排查</h2>
    <div class="hint">
      1. 手机和电脑必须连同一个 Wi-Fi（手机用流量打不开电脑地址）。<br />
      2. 电脑端要开着书童后端，设置页「手机投递」开关要打开。<br />
      3. 还不行就在电脑上换一个局域网地址重新生成二维码，或临时关闭电脑防火墙再试。<br />
      4. 公司 / 校园网常做设备隔离，这种情况用手机热点让电脑连上来更稳。
    </div>
  </div>

<script>
(function () {
  var STORAGE_TOKEN = 'pageboy.capture.token';
  var STORAGE_HISTORY = 'pageboy.capture.history';
  // 旧键仍读：升级前扫码填过令牌的设备不用重新配
  var LEGACY_TOKEN = 'bilinote.capture.token';
  var LEGACY_HISTORY = 'bilinote.capture.history';
  var STATUS_LABELS = {
    PENDING: '排队中', PARSING: '解析中', DOWNLOADING: '下载中', TRANSCRIBING: '转写中',
    SUMMARIZING: '总结中', FORMATTING: '排版中', SAVING: '保存中',
    SUCCESS: '已完成', FAILED: '失败', INTERRUPTED: '已中断', CANCELLED: '已取消'
  };
  var DONE_STATUS = { SUCCESS: 1, FAILED: 1, INTERRUPTED: 1, CANCELLED: 1 };

  var el = function (id) { return document.getElementById(id); };
  var state = { token: '', info: null, tasks: [] };

  function escapeHtml(text) {
    return String(text == null ? '' : text).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  function banner(kind, text) {
    var wrap = el('banners');
    var div = document.createElement('div');
    div.className = 'banner ' + kind;
    div.innerHTML = text;
    wrap.appendChild(div);
    return div;
  }

  function clearBanners() { el('banners').innerHTML = ''; }

  function readTokenFromHash() {
    var hash = String(location.hash || '');
    var match = hash.match(/(?:^#|&)t=([^&]+)/);
    if (!match) return '';
    try {
      if (history.replaceState) history.replaceState(null, '', location.pathname + location.search);
    } catch (e) {}
    return decodeURIComponent(match[1]);
  }

  function loadToken() {
    var fromHash = readTokenFromHash();
    if (fromHash) {
      try { localStorage.setItem(STORAGE_TOKEN, fromHash); } catch (e) {}
      return fromHash;
    }
    try {
      var saved = localStorage.getItem(STORAGE_TOKEN);
      if (saved) return saved;
      // 旧键兜底：升级前配过令牌的设备直接沿用，并顺手迁到新键
      var legacy = localStorage.getItem(LEGACY_TOKEN);
      if (legacy) { localStorage.setItem(STORAGE_TOKEN, legacy); return legacy; }
      return '';
    } catch (e) { return ''; }
  }

  function saveToken(value) {
    state.token = value || '';
    try {
      if (state.token) localStorage.setItem(STORAGE_TOKEN, state.token);
      else localStorage.removeItem(STORAGE_TOKEN);
    } catch (e) {}
    renderPairState();
  }

  function renderPairState() {
    var hint = el('pair-state');
    var form = el('pair-form');
    var toggle = el('toggle-pair');
    if (state.token) {
      hint.innerHTML = '已保存投递令牌（' + escapeHtml(state.token.slice(0, 6)) + '…）。手机下次打开可直接投递。';
      form.classList.add('hidden');
      toggle.classList.remove('hidden');
      toggle.textContent = '更换令牌';
    } else {
      hint.innerHTML = '还没有令牌：请先在电脑端「设置 → 手机投递」生成，然后扫码或在这里粘贴。';
      form.classList.remove('hidden');
      toggle.classList.add('hidden');
    }
  }

  function loadHistory() {
    try {
      var raw = localStorage.getItem(STORAGE_HISTORY) || localStorage.getItem(LEGACY_HISTORY);
      var list = raw ? JSON.parse(raw) : [];
      return Array.isArray(list) ? list.slice(0, 10) : [];
    } catch (e) { return []; }
  }

  function saveHistory(list) {
    try { localStorage.setItem(STORAGE_HISTORY, JSON.stringify(list.slice(0, 10))); } catch (e) {}
  }

  function tagClass(status) {
    if (status === 'SUCCESS') return 'tag ok';
    if (DONE_STATUS[status]) return 'tag bad';
    return 'tag run';
  }

  function renderHistory() {
    var list = loadHistory();
    var box = el('history');
    if (!list.length) {
      box.className = 'muted';
      box.textContent = '还没有提交记录';
      return;
    }
    box.className = '';
    box.innerHTML = list.map(function (item) {
      var label = STATUS_LABELS[item.status] || item.status || '排队中';
      return '<div class="item">' +
        '<span class="' + tagClass(item.status) + '">' + escapeHtml(label) + '</span>' +
        '<div class="t">' + escapeHtml(item.title || item.url) + '</div>' +
        '<div class="m">' + escapeHtml(item.time || '') + ' · 任务 ' + escapeHtml((item.task_id || '').slice(0, 8)) + '</div>' +
        '</div>';
    }).join('');
  }

  function renderRecent(items) {
    var box = el('recent');
    if (!items || !items.length) {
      box.className = 'muted';
      box.textContent = '还没有投递记录';
      return;
    }
    box.className = '';
    box.innerHTML = items.map(function (item) {
      var label = item.status_label || STATUS_LABELS[item.status] || item.status || '';
      var progress = typeof item.progress === 'number' && item.progress > 0 ? ' · ' + item.progress + '%' : '';
      var stage = item.stage ? ' · ' + item.stage : '';
      return '<div class="item">' +
        '<span class="' + tagClass(item.status) + '">' + escapeHtml(label) + '</span>' +
        '<span class="tag">' + escapeHtml(item.platform_label || item.platform || '') + '</span>' +
        '<div class="t">' + escapeHtml(item.title || item.video_url) + '</div>' +
        '<div class="m">' + escapeHtml(item.created_at || '') + progress + escapeHtml(stage) + '</div>' +
        '</div>';
    }).join('');
  }

  function applyOptions(info) {
    var style = el('note-style');
    var depth = el('note-depth');
    if (info && info.note_style_types && info.note_style_types.length) {
      style.innerHTML = info.note_style_types.map(function (item) {
        return '<option value="' + escapeHtml(item.value) + '"' + (item.value === 'general' ? ' selected' : '') + '>' + escapeHtml(item.label) + '</option>';
      }).join('');
    }
    if (info && info.note_depths && info.note_depths.length) {
      depth.innerHTML = info.note_depths.map(function (item) {
        return '<option value="' + escapeHtml(item.value) + '"' + (item.value === 'standard' ? ' selected' : '') + '>' + escapeHtml(item.label) + '</option>';
      }).join('');
    }
  }

  function fetchJson(url, options) {
    return fetch(url, options || {}).then(function (response) {
      return response.json().catch(function () { return {}; }).then(function (body) {
        return { ok: response.ok, status: response.status, body: body || {} };
      });
    });
  }

  function authHeaders(extra) {
    var headers = { 'Content-Type': 'application/json' };
    if (state.token) headers['Authorization'] = 'Bearer ' + state.token;
    if (extra) for (var key in extra) headers[key] = extra[key];
    return headers;
  }

  function refreshRecent() {
    if (!state.token) { renderRecent([]); return Promise.resolve(); }
    return fetchJson('/api/capture/recent?limit=8', { headers: authHeaders() })
      .then(function (res) {
        if (res.status === 401) {
          state.token = '';
          renderPairState();
          renderRecent([]);
          banner('warn', '投递令牌已失效，请在电脑端重新生成后扫码。');
          return;
        }
        if (res.ok && res.body.code === 0) renderRecent((res.body.data || {}).items || []);
      })
      .catch(function () {});
  }

  function loadInfo() {
    return fetchJson('/api/capture/info').then(function (res) {
      if (!res.ok || res.body.code !== 0) throw new Error('info-failed');
      state.info = res.body.data || {};
      applyOptions(state.info);
      if (state.info.enabled === false) {
        banner('warn', '电脑端已关闭手机投递：请打开电脑端「设置 → 手机投递」的开关后再投递。');
      }
      if (!state.info.token || !state.info.token.exists) {
        banner('info', '电脑端还没有投递令牌：请在「设置 → 手机投递」生成后再来投递。');
      }
      var server = state.info.server || {};
      if (server.loopback_only) {
        banner('warn', '电脑上的服务只监听了 127.0.0.1，手机连不上：请以 BACKEND_HOST=0.0.0.0 重启后端。');
      }
      renderRecent(state.info.recent || []);
    }).catch(function () {
      banner('err', '连不上电脑上的书童后端：请确认手机和电脑在同一个 Wi-Fi，且电脑端后端已启动。');
    });
  }

  function pollTasks() {
    var ids = state.tasks.filter(function (task) { return !DONE_STATUS[task.status]; }).map(function (task) { return task.task_id; });
    if (!ids.length) return;
    var query = ids.map(function (id) { return 'task_ids=' + encodeURIComponent(id); }).join('&');
    fetchJson('/api/tasks/batch_status?' + query)
      .then(function (res) {
        if (!res.ok || res.body.code !== 0) return;
        var items = (res.body.data || {}).items || [];
        var byId = {};
        items.forEach(function (item) { byId[item.task_id] = item; });
        state.tasks.forEach(function (task) {
          var latest = byId[task.task_id];
          if (!latest) return;
          task.status = latest.status || task.status;
          task.stage = latest.stage || task.stage;
          task.progress = latest.progress || task.progress;
        });
        var history = loadHistory().map(function (item) {
          var match = state.tasks.filter(function (task) { return task.task_id === item.task_id; })[0];
          if (match) item.status = match.status;
          return item;
        });
        saveHistory(history);
        renderHistory();
      })
      .catch(function () {});
  }

  function handleError(res) {
    var msg = (res.body && res.body.msg) || '';
    if (res.status === 401) {
      state.token = '';
      renderPairState();
      return '投递令牌无效或已过期：请在电脑端「设置 → 手机投递」重新生成令牌，再重新扫码。';
    }
    if (res.status === 403) {
      return msg || '投递被拒绝：手机投递仅支持局域网访问。';
    }
    if (res.status === 413) {
      return msg || '内容太长，请缩短备注后再试。';
    }
    if (res.status === 429) {
      return msg || '投递太频繁，请稍后再试。';
    }
    if (res.status === 400) {
      return msg || '这条链接暂时不支持，请换 B站 / YouTube / 抖音 / 快手 链接。';
    }
    return msg || ('投递失败（HTTP ' + res.status + '）');
  }

  function renderSuccess(data) {
    var lines = [];
    if (data.deduped) {
      lines.push('<div class="banner ok"><strong>这个视频已经在队列里了</strong><br />任务 ' + escapeHtml((data.task_id || '').slice(0, 8)) + ' 正在处理，不用重复提交。</div>');
    } else {
      lines.push('<div class="banner ok"><strong>已加入队列，电脑上会开始处理</strong><br />任务 ' + escapeHtml((data.task_id || '').slice(0, 8)) + '，完成后可在电脑端查看笔记。</div>');
    }
    if (data.previous_task) {
      lines.push('<div class="banner info">这个链接以前投递过（任务 ' + escapeHtml((data.previous_task.task_id || '').slice(0, 8)) + '，' + escapeHtml(data.previous_task.status_label || '') + '），本次已重新入队。</div>');
    }
    el('result').innerHTML = lines.join('');
  }

  function submitForm(event) {
    event.preventDefault();
    var url = el('url').value.trim();
    var note = el('note').value.trim();
    if (!state.token) {
      el('result').innerHTML = '<div class="banner err">还没有投递令牌：请在电脑端生成后扫码，或在上方粘贴令牌。</div>';
      return;
    }
    if (!url) {
      el('result').innerHTML = '<div class="banner err">请先粘贴视频链接。</div>';
      return;
    }
    var button = el('submit');
    button.disabled = true;
    el('result').innerHTML = '<div class="banner info">提交中…</div>';
    fetchJson('/api/capture', {
      method: 'POST',
      headers: authHeaders(),
      body: JSON.stringify({
        url: url,
        note: note || null,
        note_style_type: el('note-style').value,
        note_depth: el('note-depth').value
      })
    }).then(function (res) {
      if (!res.ok || res.body.code !== 0) {
        el('result').innerHTML = '<div class="banner err">' + escapeHtml(handleError(res)) + '</div>';
        return;
      }
      var data = res.body.data || {};
      renderSuccess(data);
      var history = loadHistory();
      history.unshift({
        task_id: data.task_id,
        url: url,
        title: note || url,
        status: data.status || 'PENDING',
        time: new Date().toLocaleString('zh-CN', { hour12: false })
      });
      saveHistory(history);
      renderHistory();
      state.tasks.push({ task_id: data.task_id, status: data.status || 'PENDING' });
      el('url').value = '';
      el('note').value = '';
      refreshRecent();
      pollTasks();
    }).catch(function () {
      el('result').innerHTML = '<div class="banner err">连不上电脑上的书童：请确认手机和电脑在同一个 Wi-Fi，且电脑端后端已启动。</div>';
    }).then(function () {
      button.disabled = false;
    });
  }

  function bind() {
    el('capture-form').addEventListener('submit', submitForm);
    el('save-token').addEventListener('click', function () {
      var value = el('token').value.trim();
      if (!value) return;
      saveToken(value);
      el('token').value = '';
      refreshRecent();
      banner('info', '令牌已保存，可以投递了。');
    });
    el('toggle-pair').addEventListener('click', function () {
      saveToken('');
      el('pair-form').classList.remove('hidden');
      el('toggle-pair').classList.add('hidden');
    });
  }

  function boot() {
    try {
      state.token = loadToken();
      renderPairState();
      renderHistory();
      bind();
      loadInfo().then(refreshRecent);
      setInterval(pollTasks, 5000);
      setInterval(refreshRecent, 8000);
    } catch (e) {
      banner('err', '页面初始化失败：请刷新重试。如果一直这样，请把这段提示截图反馈。');
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
})();
</script>
</body>
</html>
"""


def _options_html(options, selected: Optional[str]) -> str:
    return "".join(
        f'<option value="{item["value"]}"{" selected" if item["value"] == selected else ""}>'
        f'{item["label"]}</option>'
        for item in options
    )


@page_router.get("/capture", response_class=HTMLResponse)
def capture_page():
    """移动优先投递页：纯 HTML + 原生 fetch，不需要登录也不需要前端构建产物。"""
    options = capture_service.note_style_options()
    html = (
        _CAPTURE_PAGE.replace("__PLATFORM_TEXT__", " / ".join(capture_service.PLATFORM_LABELS.values()))
        .replace("__NOTE_TYPE_OPTIONS__", _options_html(options["types"], "general"))
        .replace("__NOTE_DEPTH_OPTIONS__", _options_html(options["depths"], "standard"))
    )
    return HTMLResponse(html)
