"""documents 表的轻量兼容迁移。

项目没有 Alembic，`create_all()` 只会补新表、不会给已有表加列。
服务端笔记库地基先上线时，documents 表没有知识库导出需要的
key_points / quotes / status / updated_at，这里在启动时按需 ALTER TABLE 补列。

幂等：每次启动都检查实际列，存在则跳过。
"""

from typing import List, Optional

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

from app.db.engine import get_engine
from app.utils.logger import get_logger

logger = get_logger(__name__)

# 列名 -> (DDL 类型, 默认值表达式)；默认值必须是常量，SQLite 的 ADD COLUMN 才允许
_DOCUMENT_COLUMNS = {
    "key_points": ("TEXT", "'[]'"),
    "quotes": ("TEXT", "'[]'"),
    "status": ("VARCHAR(32)", "'processed'"),
    "updated_at": ("DATETIME", None),
}


def ensure_documents_compat_columns(engine: Optional[Engine] = None) -> List[str]:
    """给已存在的 documents 表补齐知识库所需列，返回本次新增的列名。"""
    target_engine = engine or get_engine()
    inspector = inspect(target_engine)
    if "documents" not in inspector.get_table_names():
        return []

    existing = {column["name"] for column in inspector.get_columns("documents")}
    added: List[str] = []

    with target_engine.begin() as conn:
        for name, (ddl_type, default) in _DOCUMENT_COLUMNS.items():
            if name in existing:
                continue
            ddl = f"ALTER TABLE documents ADD COLUMN {name} {ddl_type}"
            # updated_at 不能带 NOT NULL（老行没有值），先加列再回填
            if default is not None:
                ddl += f" NOT NULL DEFAULT {default}"
            conn.execute(text(ddl))
            added.append(name)

        if "updated_at" in added:
            conn.execute(
                text(
                    "UPDATE documents SET updated_at = created_at "
                    "WHERE updated_at IS NULL AND created_at IS NOT NULL"
                )
            )

    if added:
        logger.info(f"documents 表已补列：{', '.join(added)}")
    return added
