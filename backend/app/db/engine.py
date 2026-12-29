import os
from pathlib import Path
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base
from dotenv import load_dotenv

load_dotenv()

# 默认 SQLite，如果想换 PostgreSQL 或 MySQL，可以直接改 .env
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///pageboy.db")

LEGACY_DB_FILENAME = "bili_note.db"
DB_FILENAME = "pageboy.db"


def _migrate_legacy_sqlite(url: str) -> None:
    """把旧的 bili_note.db 就地改名为 pageboy.db。

    只在「用的是默认相对库名、目标库还不存在、旧库存在」时动手，
    不覆盖任何已存在的新库，也不碰用户显式配置的 DATABASE_URL 指向的其它路径。
    """
    prefix = "sqlite:///"
    if not url.startswith(prefix):
        return
    raw = url[len(prefix):]
    if not raw or raw.startswith("/"):
        return  # 绝对路径由调用方自己负责
    legacy = Path(raw)
    if legacy.name != LEGACY_DB_FILENAME:
        return
    target = legacy.with_name(DB_FILENAME)
    if target.exists() or not legacy.exists():
        return
    try:
        legacy.replace(target)
        for suffix in ("-wal", "-shm"):
            sidecar = Path(str(legacy) + suffix)
            if sidecar.exists():
                sidecar.replace(Path(str(target) + suffix))
    except OSError:
        # 迁移失败就继续用旧库名启动，绝不因为改名丢数据
        pass


_migrate_legacy_sqlite(DATABASE_URL)

# SQLite 需要特定连接参数，其他数据库不需要
engine_args = {}
if DATABASE_URL.startswith("sqlite"):
    # timeout：队列状态会从多个后台线程写库，等锁比直接抛 "database is locked" 更稳
    engine_args["connect_args"] = {"check_same_thread": False, "timeout": 30}

_pool_args = {}
if not DATABASE_URL.startswith("sqlite"):
    _pool_args = {
        "pool_size": int(os.getenv("DB_POOL_SIZE", "10")),
        "max_overflow": int(os.getenv("DB_MAX_OVERFLOW", "20")),
        "pool_pre_ping": True,
    }

engine = create_engine(
    DATABASE_URL,
    echo=os.getenv("SQLALCHEMY_ECHO", "false").lower() == "true",
    **engine_args,
    **_pool_args,
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()


def get_engine():
    return engine


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
