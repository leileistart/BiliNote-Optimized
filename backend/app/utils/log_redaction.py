"""日志脱敏：投递令牌不能以明文形式落进访问日志。

手机投递支持 ``?token=<令牌>`` 这种脚本友好写法，而 uvicorn 的访问日志默认会
把完整路径（含 query）打出来。这里给 ``uvicorn.access`` 装一个过滤器，
把 ``token=`` 后面的值替换成 ``***``，应用日志同理。
"""

import logging
import re

MASK = "***"
_TOKEN_QUERY_RE = re.compile(r"(?i)(\b(?:token|access_token|api_key)=)([^&\s\"']*)")
_BEARER_RE = re.compile(r"(?i)(bearer\s+)([A-Za-z0-9._\-]+)")


def mask_query_token(text: str) -> str:
    """把 URL / 日志文本里的令牌参数替换成 ***。"""
    if not isinstance(text, str) or not text:
        return text
    masked = _TOKEN_QUERY_RE.sub(lambda m: f"{m.group(1)}{MASK}", text)
    return _BEARER_RE.sub(lambda m: f"{m.group(1)}{MASK}", masked)


class SecretRedactingFilter(logging.Filter):
    """改写日志记录里的令牌，保持其余内容不变。"""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            if isinstance(record.msg, str) and ("token=" in record.msg or "Bearer" in record.msg):
                record.msg = mask_query_token(record.msg)

            args = record.args
            if isinstance(args, dict):
                record.args = {
                    key: mask_query_token(value) if isinstance(value, str) else value
                    for key, value in args.items()
                }
            elif isinstance(args, tuple):
                record.args = tuple(
                    mask_query_token(value) if isinstance(value, str) else value for value in args
                )
        except Exception:  # noqa: BLE001 - 脱敏失败绝不能让日志系统抛错
            return True
        return True


_INSTALLED: set = set()


def install_access_log_redaction(logger_name: str = "uvicorn.access") -> None:
    """幂等地给指定 logger 装上脱敏过滤器。"""
    if logger_name in _INSTALLED:
        return
    target = logging.getLogger(logger_name)
    target.addFilter(SecretRedactingFilter())
    _INSTALLED.add(logger_name)



