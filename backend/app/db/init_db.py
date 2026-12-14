from app.db.models.models import Model
from app.db.models.providers import Provider
from app.db.models.video_tasks import VideoTask
# 笔记库地基表（documents / tags / collections 及关联表）
from app.db.models.documents import (  # noqa: F401
    Collection,
    Document,
    DocumentCollection,
    DocumentTag,
    Tag,
)
# 知识库配置 / 导出流水表
from app.db.models.knowledge import KnowledgeConfig, KnowledgeExport  # noqa: F401
from app.db.engine import get_engine, Base


def init_db():
    engine = get_engine()

    Base.metadata.create_all(bind=engine)

    # 老库的 documents 表可能缺少知识库扩展列，启动时按需 ALTER TABLE 补齐
    from app.db.knowledge_migrations import ensure_documents_compat_columns
    ensure_documents_compat_columns(engine)