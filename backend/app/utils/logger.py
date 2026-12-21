import logging
import sys
from pathlib import Path

from app.utils.log_redaction import SecretRedactingFilter, install_log_redaction

# 日志目录
LOG_DIR = Path("logs")
LOG_DIR.mkdir(exist_ok=True)

# 日志格式
formatter = logging.Formatter(
    fmt="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S"
)

# 控制台输出
console_handler = logging.StreamHandler(sys.stdout)
console_handler.setFormatter(formatter)

# 文件输出
file_handler = logging.FileHandler(LOG_DIR / "app.log", encoding="utf-8")
file_handler.setFormatter(formatter)

# 全局日志脱敏：API Key / Bearer / token 一律打码成「前 4 位 + ***」。
# 装在 handler 上而不是逐个 logger 上，所以现有日志调用一行都不用改。
for _handler in (console_handler, file_handler):
    _handler.addFilter(SecretRedactingFilter())

# uvicorn 访问日志等后创建的 handler，也一并覆盖（幂等）
install_log_redaction()


# 获取日志器

def get_logger(name: str) -> logging.Logger:
    logger = logging.getLogger(name)
    if not logger.handlers:
        logger.setLevel(logging.INFO)
        logger.addHandler(console_handler)
        logger.addHandler(file_handler)
        logger.propagate = False
    return logger
