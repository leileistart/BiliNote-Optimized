"""全局日志脱敏单测：API Key / Bearer / api_key / token 不得明文落盘。"""

import logging

from app.utils.log_redaction import (
    MASK,
    SecretRedactingFilter,
    install_log_redaction,
    mask_secret,
    redact_text,
)


def test_mask_secret_keeps_first_four_chars():
    assert mask_secret("sk-1234567890abcdef") == "sk-1***"
    assert mask_secret("abcdef") == "abcd***"
    # 太短的值直接全遮，避免泄露
    assert mask_secret("abc") == MASK
    assert mask_secret("") == MASK


def test_redact_sk_style_api_key():
    text = "provider=deepseek key: sk-1234567890abcdefghij"
    redacted = redact_text(text)
    assert "sk-1***" in redacted
    assert "1234567890abcdefghij" not in redacted


def test_redact_authorization_bearer():
    text = 'Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.payload.sig'
    redacted = redact_text(text)
    assert "Bearer eyJh***" in redacted
    assert "payload.sig" not in redacted


def test_redact_api_key_and_token_kv_forms():
    text = (
        "POST /api/capture?token=blc_leaked123&x=1 "
        'headers={"api_key": "sk-proj-abcdefgh"} '
        "x-api-key: abcd1234efgh "
        "apikey=zzzz9999yyyy "
        "xsec_token=abc123xyz"
    )
    redacted = redact_text(text)
    assert "blc_leaked123" not in redacted
    assert "token=blc_***" in redacted
    assert "sk-proj-abcdefgh" not in redacted
    assert "sk-p***" in redacted
    assert "abcd1234efgh" not in redacted
    assert "zzzz9999yyyy" not in redacted
    assert "abc123xyz" not in redacted
    assert "x=1" in redacted


def test_redact_is_idempotent():
    text = "Authorization: Bearer abcdefghij token=blc_leaked123"
    once = redact_text(text)
    assert redact_text(once) == once


def test_redact_keeps_plain_text_untouched():
    text = "长视频分层摘要完成：章节=12，失败章节=[]"
    assert redact_text(text) == text


def test_filter_redacts_formatted_args():
    record = logging.LogRecord(
        name="uvicorn.access",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg='%s - "%s %s HTTP/%s" %d',
        args=("127.0.0.1:5000", "POST", "/api/capture?token=blc_leaked", "1.1", 200),
        exc_info=None,
    )
    SecretRedactingFilter().filter(record)
    rendered = record.getMessage()
    assert "blc_leaked" not in rendered
    assert "token=blc_***" in rendered


def test_filter_redacts_exception_traceback():
    try:
        raise RuntimeError("调用失败，api_key=sk-leaked-in-traceback")
    except RuntimeError:
        import sys

        record = logging.LogRecord(
            name="app.services.note",
            level=logging.ERROR,
            pathname=__file__,
            lineno=1,
            msg="总结失败",
            args=(),
            exc_info=sys.exc_info(),
        )
    SecretRedactingFilter().filter(record)
    assert "sk-leaked" not in (record.exc_text or "")


def test_install_covers_root_and_uvicorn_loggers():
    install_log_redaction()
    for name in ("", "uvicorn", "uvicorn.access", "uvicorn.error"):
        logger = logging.getLogger(name)
        assert any(
            isinstance(item, SecretRedactingFilter) for item in logger.filters
        ), f"{name or 'root'} 缺少脱敏过滤器"


def test_business_logger_handlers_are_filtered():
    # 其它用例可能往 sys.modules 注入了 app.utils.logger 替身，这里按文件路径加载真实模块
    import importlib.util
    from pathlib import Path

    logger_path = Path(__file__).resolve().parents[1] / "app" / "utils" / "logger.py"
    spec = importlib.util.spec_from_file_location("bilinote_logger_under_test", logger_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    for handler in (module.console_handler, module.file_handler):
        assert any(isinstance(item, SecretRedactingFilter) for item in handler.filters)
