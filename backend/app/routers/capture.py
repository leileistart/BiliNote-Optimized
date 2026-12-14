"""手机投递接口与投递页。

接口（前缀 /api）：
  POST   /api/capture/token   生成 / 轮换投递令牌，明文只返回这一次
  GET    /api/capture/token   令牌状态（是否存在、创建时间、最近使用）
  DELETE /api/capture/token   作废令牌
  POST   /api/capture         投递一条视频链接（Bearer 或 ?token=）

页面（无前缀）：
  GET /capture                极简手机投递页，不依赖前端框架、不需要登录

约定：投递接口面向脚本 / 手机浏览器，错误用真实 HTTP 状态码
（400 / 401 / 413 / 429 / 500），响应体仍是项目统一的 {code,msg,data}。
"""

import json
import os
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, Request
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db.engine import get_db
from app.services import capture_service
from app.services.capture_service import CaptureError
from app.services.capture_token import issue_token, revoke_token, token_state, verify_token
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


def _error(status_code: int, msg: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"code": status_code, "msg": msg, "data": None},
    )


def _extract_token(request: Request) -> str:
    """优先 Authorization: Bearer，其次 ?token=。"""
    header = request.headers.get("authorization") or ""
    if header.lower().startswith("bearer "):
        return header[7:].strip()
    query_token = request.query_params.get("token")
    if query_token:
        return query_token.strip()
    return ""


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
    # 1) 限流：先于令牌校验，避免用错误令牌暴力试探
    capture_service.capture_limiter.limit = capture_service.rate_limit()
    allowed, retry_after = capture_service.capture_limiter.allow(_client_key(request))
    if not allowed:
        response = _error(429, f"投递太频繁，请 {retry_after} 秒后再试")
        response.headers["Retry-After"] = str(retry_after)
        return response

    # 2) 令牌：Bearer 优先，其次 ?token=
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

    # 3) 复用现有任务队列
    try:
        payload = capture_service.enqueue_capture(
            background_tasks, data.url, note=data.note, db=db
        )
    except CaptureError as e:
        return _error(400, str(e))
    except Exception as e:
        logger.error(f"手机投递入队失败 (url={data.url})：{e}", exc_info=True)
        return _error(500, f"投递失败：{e}")

    msg = "该视频已有进行中的任务，已复用" if payload.get("deduped") else "已入队"
    return R.success(data=payload, msg=msg)


# ---------------- 投递页 ----------------


_CAPTURE_PAGE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover" />
<title>BiliNote 手机投递</title>
<style>
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; padding: 20px 16px 40px;
    font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif;
    background: #f5f6f8; color: #1f2328;
  }}
  h1 {{ font-size: 18px; margin: 4px 0 4px; }}
  p.tip {{ font-size: 13px; color: #6b7280; margin: 0 0 18px; line-height: 1.5; }}
  form {{ background: #fff; border-radius: 12px; padding: 16px; box-shadow: 0 1px 3px rgba(0,0,0,.08); }}
  label {{ display: block; font-size: 13px; color: #4b5563; margin: 12px 0 6px; }}
  label:first-of-type {{ margin-top: 0; }}
  input, textarea {{
    width: 100%; font-size: 16px; padding: 11px 12px; border: 1px solid #d1d5db;
    border-radius: 8px; background: #fafafa; color: #1f2328;
  }}
  input:focus, textarea:focus {{ outline: none; border-color: #2563eb; background: #fff; }}
  button {{
    width: 100%; margin-top: 18px; padding: 13px; font-size: 16px; font-weight: 600;
    color: #fff; background: #2563eb; border: 0; border-radius: 8px;
  }}
  button:disabled {{ background: #93b4f5; }}
  #result {{ margin-top: 16px; font-size: 14px; line-height: 1.6; word-break: break-all; }}
  .ok {{ color: #047857; }}
  .err {{ color: #b91c1c; }}
  .card {{ background: #fff; border-radius: 12px; padding: 14px; box-shadow: 0 1px 3px rgba(0,0,0,.08); }}
  a {{ color: #2563eb; }}
</style>
</head>
<body>
  <h1>BiliNote 手机投递</h1>
  <p class="tip">贴入 {platforms} 链接即可加入生成队列，笔记在电脑端完成后可查看。</p>
  <form id="capture-form">
    <label for="token">投递令牌</label>
    <input id="token" name="token" type="password" autocomplete="off" placeholder="以 blc_ 开头的令牌" required />
    <label for="url">视频链接</label>
    <input id="url" name="url" type="url" inputmode="url" autocomplete="off" placeholder="https://" required />
    <label for="note">备注（可选）</label>
    <input id="note" name="note" type="text" autocomplete="off" placeholder="例如：地铁上看到的" maxlength="200" />
    <button id="submit" type="submit">投递</button>
  </form>
  <div id="result"></div>
<script>
  const form = document.getElementById('capture-form');
  const result = document.getElementById('result');
  const button = document.getElementById('submit');

  function show(html, kind) {{
    result.className = kind || '';
    result.innerHTML = html;
  }}

  function escapeHtml(text) {{
    return String(text == null ? '' : text).replace(/[&<>"']/g, function (c) {{
      return {{'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}}[c];
    }});
  }}

  form.addEventListener('submit', async function (event) {{
    event.preventDefault();
    const token = document.getElementById('token').value.trim();
    const url = document.getElementById('url').value.trim();
    const note = document.getElementById('note').value.trim();
    if (!token || !url) {{ show('请填写令牌和链接', 'err'); return; }}

    button.disabled = true;
    show('提交中…');
    try {{
      const response = await fetch('/api/capture', {{
        method: 'POST',
        headers: {{ 'Content-Type': 'application/json', 'Authorization': 'Bearer ' + token }},
        body: JSON.stringify({{ url: url, note: note || null }}),
      }});
      const body = await response.json().catch(function () {{ return {{}}; }});
      if (!response.ok || body.code !== 0) {{
        show(escapeHtml(body.msg || ('投递失败（HTTP ' + response.status + '）')), 'err');
        return;
      }}
      const data = body.data || {{}};
      const parts = ['<div class="card"><strong class="ok">' +
        (data.deduped ? '该视频已在队列中' : '已入队') + '</strong>'];
      parts.push('<div>任务号：' + escapeHtml(data.task_id) + '</div>');
      if (data.status_url) {{
        parts.push('<div><a href="' + escapeHtml(data.status_url) + '" target="_blank" rel="noreferrer">查看任务状态</a></div>');
      }}
      parts.push('</div>');
      show(parts.join(''), 'ok');
      document.getElementById('url').value = '';
      document.getElementById('note').value = '';
    }} catch (err) {{
      show('网络异常，请确认后端地址可访问：' + escapeHtml(err), 'err');
    }} finally {{
      button.disabled = false;
    }}
  }});
</script>
</body>
</html>
"""


@page_router.get("/capture", response_class=HTMLResponse)
def capture_page():
    """极简投递页：纯 HTML + 原生 fetch，不需要登录也不需要前端构建产物。"""
    platforms = " / ".join(capture_service.PLATFORM_LABELS.values())
    return HTMLResponse(_CAPTURE_PAGE.format(platforms=platforms))
