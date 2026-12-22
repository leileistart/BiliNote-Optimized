"""兼容别名：`python -m cli.bilinote` 仍可用。

真正的实现已经迁到 `cli/pageboy.py`，这里只转发，避免老脚本 / 文档里的
`python -m cli.bilinote` 直接断掉。
"""

import sys

from cli.pageboy import (  # noqa: F401
    EXIT_ERROR,
    EXIT_NOT_FOUND,
    EXIT_OK,
    EXIT_TASK_FAILED,
    EXIT_TIMEOUT,
    build_parser,
    main,
)

if __name__ == "__main__":
    sys.exit(main())
