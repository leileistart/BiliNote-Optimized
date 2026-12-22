"""日志脱敏：任何日志（业务 logger + uvicorn 访问日志）都不能出现明文密钥。

真实机器上 ``app.log`` 里出现过完整的 DeepSeek Key 明文。这里在 logging filter
层统一打码，调用方不需要逐个改日志语句：

  - ``sk-`` 开头的模型 Key（OpenAI / DeepSeek / 兼容网关）
  - ``Authorization: Bearer <token>``（任意大小写、带引号也认）
  - ``api_key=`` / ``x-api-key:`` / ``"api_key": "..."``
  - ``token=``（含手机投递令牌 ``/api/capture?token=...``）、``secret=``、``password=``

打码规则统一为「前 4 位 + ***」，既能定位是哪把 Key，又不泄露剩余部分。
"""

import logging
import re
from typing import Any

MASK = "***"

# 需要打码的键名：api_key / x-api-key / token / access_token / secret / password / 小红书 xsec_token
_SECRET_KEY = (
    r"(?:api[_-]?key|apikey|x-api-key|access[_-]?token|refresh[_-]?token|auth[_-]?token|"
    r"id[_-]?token|xsec_token|token|secret|password)"
)

# Authorization: Bearer <token> / "Bearer <token>"；末尾 (?!\*) 保证重复执行不变形
_BEARER_RE = re.compile(r"(?i)\b(bearer)(\s+)([A-Za-z0-9._~+/=\-]{4,})(?!\*)")
# sk-xxx / sk-proj-xxx
_SK_RE = re.compile(r"\bsk-[A-Za-z0-9_\-]{6,}")
# key=value / key: value / "key": "value" / ?key=value
_SECRET_KV_RE = re.compile(
    r"(?i)(\b" + _SECRET_KEY + r"\b[\"']?\s*[=:]\s*)([\"']?)([A-Za-z0-9._~+/=\-]{4,})(\2)(?!\*)"
)

_INSTALLED_LOGGERS: set[str] = set()

# 默认覆盖：根 logger + uvicorn（业务 logger 由 app.utils.logger 自行安装）
_DEFAULT_LOGGERS = ("", "uvicorn", "uvicorn.access", "uvicorn.error")


def mask_secret(value: Any) -> str:
    """把密钥打码成「前 4 位 + ***」；太短的值直接全遮。"""
    text = str(value or "")
    if len(text) <= 4:
        return MASK
    return f"{text[:4]}{MASK}"


def redact_text(text: Any) -> Any:
    """对一段日志文本做脱敏；非字符串原样返回。"""
    if not isinstance(text, str) or not text:
        return text

    value = _BEARER_RE.sub(
        lambda match: f"{match.group(1)}{match.group(2)}{mask_secret(match.group(3))}",
        text,
    )
    # 先按 key=value 整体打码（api_key=sk-xxx 时保留整串的前 4 位），
    # 再扫裸的 sk- Key，避免把已经打码的片段二次覆盖成 ***
    value = _SECRET_KV_RE.sub(
        lambda match: (
            f"{match.group(1)}{match.group(2)}{mask_secret(match.group(3))}{match.group(4)}"
        ),
        value,
    )
    value = _SK_RE.sub(lambda match: mask_secret(match.group(0)), value)
    return value


def mask_query_token(text: str) -> str:
    """兼容旧调用名：把 URL / 日志文本里的令牌打码。"""
    return redact_text(text)


class SecretRedactingFilter(logging.Filter):
    """在 filter 层改写日志记录，保证所有 handler 输出都是脱敏后的文本。"""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:  # noqa: BLE001 - 脱敏失败绝不能让日志系统抛错
            return True

        try:
            redacted = redact_text(message)
            exc_text = None
            if record.exc_info and not record.exc_text:
                exc_text = redact_text(logging.Formatter().formatException(record.exc_info))
        except Exception:  # noqa: BLE001
            return True

        if redacted != message:
            # 先按原参数格式化再整体打码，args 里带的 Key 也不会漏
            record.msg = redacted
            record.args = None
        if exc_text is not None:
            record.exc_text = exc_text
        return True


def install_log_redaction(*logger_names: str) -> None:
    """幂等地给指定 logger 及其 handler 装上脱敏过滤器。

    不传参数时覆盖根 logger 与 uvicorn 全家桶；业务 logger 在
    ``app.utils.logger`` 里自带 handler，也会显式安装一次。
    """
    for name in logger_names or _DEFAULT_LOGGERS:
        target = logging.getLogger(name)
        if not any(isinstance(item, SecretRedactingFilter) for item in target.filters):
            target.addFilter(SecretRedactingFilter())
        for handler in target.handlers:
            if not any(isinstance(item, SecretRedactingFilter) for item in handler.filters):
                handler.addFilter(SecretRedactingFilter())
        _INSTALLED_LOGGERS.add(name)

    # 没有任何 handler 时 logging 会退到 lastResort（直接写 stderr），这里也覆盖
    last_resort = logging.lastResort
    if last_resort is not None and not any(
        isinstance(item, SecretRedactingFilter) for item in last_resort.filters
    ):
        last_resort.addFilter(SecretRedactingFilter())


def install_access_log_redaction(logger_name: str = "uvicorn.access") -> None:
    """兼容旧入口：现在一次覆盖根 logger + uvicorn，而不只是 access log。"""
    if logger_name not in _DEFAULT_LOGGERS:
        install_log_redaction(logger_name)
    install_log_redaction()
