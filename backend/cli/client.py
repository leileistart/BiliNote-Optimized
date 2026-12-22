"""BiliNote agent HTTP 客户端（CLI 与 MCP 服务共用）。

只依赖 httpx 与标准库，不 import 任何后端模块：
既能跟后端一起跑，也能被 agent 侧单独复制使用（依赖见 requirements-agent.txt）。

约定：所有方法只在成功时返回 data；失败一律抛 BiliNoteError，
携带后端给的稳定错误码（code）与中文说明（message），方便 agent 分支判断。
"""

import json
import os
from pathlib import Path
from typing import Any, Dict, Optional

import httpx

DEFAULT_SERVER = "http://127.0.0.1:8483"
DEFAULT_TIMEOUT = 30.0

ENV_SERVER = "BILINOTE_SERVER"
ENV_TOKEN = "BILINOTE_TOKEN"
ENV_CONFIG = "BILINOTE_CONFIG"


class BiliNoteError(Exception):
    """调用失败：code 是后端稳定错误码（网络层错误码见 client 内部常量）。"""

    def __init__(self, message: str, code: str = "error", http_status: Optional[int] = None):
        super().__init__(message)
        self.message = str(message)
        self.code = str(code or "error")
        self.http_status = http_status

    def __str__(self) -> str:
        return self.message


class BiliNoteClient:
    def __init__(
        self,
        server: Optional[str] = None,
        token: Optional[str] = None,
        timeout: float = DEFAULT_TIMEOUT,
        transport: Optional[httpx.BaseTransport] = None,
    ):
        self.server = resolve_server(server)
        self.token = resolve_token(token)
        self.timeout = timeout
        self._transport = transport

    # ---------------- 底层请求 ----------------

    def _headers(self) -> Dict[str, str]:
        headers = {"Accept": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers

    def _request(self, method: str, path: str, **kwargs) -> Dict[str, Any]:
        url = f"{self.server}{path}"
        try:
            with httpx.Client(timeout=self.timeout, transport=self._transport) as client:
                response = client.request(method, url, headers=self._headers(), **kwargs)
        except httpx.HTTPError as e:
            raise BiliNoteError(
                f"连不上 BiliNote 后端（{self.server}）：{e}。"
                "请确认后端已启动，或用 `bilinote config --server <地址>` 修改服务地址",
                code="backend_unreachable",
            ) from e

        try:
            body = response.json()
        except ValueError:
            body = {}
        if not isinstance(body, dict):
            body = {}

        code = body.get("code")
        message = str(body.get("msg") or body.get("detail") or "").strip()
        if response.status_code >= 400 or code not in (None, 0, "ok"):
            raise BiliNoteError(
                message or f"请求失败（HTTP {response.status_code}）",
                code=str(code or f"http_{response.status_code}"),
                http_status=response.status_code,
            )
        return body.get("data") or {}

    # ---------------- 业务接口 ----------------

    def submit(
        self,
        url: str,
        note_style_type: Optional[str] = None,
        note_depth: Optional[str] = None,
        transcriber_type: Optional[str] = None,
        whisper_model_size: Optional[str] = None,
        whisper_device: Optional[str] = None,
        language: Optional[str] = None,
    ) -> Dict[str, Any]:
        payload = {"url": url}
        for key, value in (
            ("note_style_type", note_style_type),
            ("note_depth", note_depth),
            ("transcriber_type", transcriber_type),
            ("whisper_model_size", whisper_model_size),
            ("whisper_device", whisper_device),
            ("language", language),
        ):
            if value:
                payload[key] = value
        return self._request("POST", "/api/agent/tasks", json=payload)

    def status(self, task_id: str) -> Dict[str, Any]:
        return self._request("GET", f"/api/agent/tasks/{task_id}")

    def note(
        self,
        task_id: str,
        include_transcript: bool = True,
        max_chars: Optional[int] = None,
    ) -> Dict[str, Any]:
        params: Dict[str, Any] = {"include_transcript": "true" if include_transcript else "false"}
        if max_chars:
            params["max_chars"] = int(max_chars)
        return self._request("GET", f"/api/agent/tasks/{task_id}/note", params=params)

    def list_tasks(self, limit: int = 10, status: Optional[str] = None) -> Dict[str, Any]:
        params: Dict[str, Any] = {"limit": int(limit)}
        if status:
            params["status"] = status
        return self._request("GET", "/api/agent/tasks", params=params)

    def cancel(self, task_id: str) -> Dict[str, Any]:
        return self._request("POST", f"/api/agent/tasks/{task_id}/cancel")


# ---------------- 配置解析 ----------------


def config_path() -> Path:
    explicit = os.getenv(ENV_CONFIG)
    if explicit:
        return Path(explicit).expanduser()
    return Path.home() / ".bilinote" / "config.json"


def load_config() -> Dict[str, Any]:
    path = config_path()
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


def save_config(**values) -> Path:
    """写入 ~/.bilinote/config.json（权限 0600：里面有令牌）。"""
    path = config_path()
    current = load_config()
    for key in ("server", "token"):
        if key in values and values[key] is not None:
            current[key] = values[key]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(current, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return path


def resolve_server(explicit: Optional[str] = None) -> str:
    """优先级：命令行参数 > 环境变量 > 配置文件 > 默认本机。

    没写协议头时按 http:// 处理（用户通常只填 IP:端口）。
    """
    value = (
        explicit
        or os.getenv(ENV_SERVER)
        or load_config().get("server")
        or DEFAULT_SERVER
    )
    text = str(value).strip().rstrip("/") or DEFAULT_SERVER
    if not text.lower().startswith(("http://", "https://")):
        text = f"http://{text}"
    return text


def resolve_token(explicit: Optional[str] = None) -> str:
    value = explicit or os.getenv(ENV_TOKEN) or load_config().get("token") or ""
    return str(value).strip()


def mask_token(token: str) -> str:
    """展示用：只露前缀，避免把令牌写进日志 / 终端回滚缓冲。"""
    text = str(token or "")
    if not text:
        return ""
    return f"{text[:8]}…" if len(text) > 8 else "…"
