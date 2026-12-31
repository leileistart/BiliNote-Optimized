# 新增表必须在这里 import，create_all 才能感知到
from app.db.models.tasks import Task  # noqa: F401
# 笔记库地基表（documents / tags / collections 及关联表）
from app.db.models.documents import (  # noqa: F401
    Collection,
    Document,
    DocumentCollection,
    DocumentTag,
    Tag,
)
from app.db.models.app_meta import AppMeta  # noqa: F401
# 知识库配置 / 导出流水表
from app.db.models.knowledge import KnowledgeConfig, KnowledgeExport  # noqa: F401
# 手机投递令牌表（单行）
from app.db.models.capture import CaptureToken  # noqa: F401
# FR-21：生成预设表
from app.db.models.presets import Preset  # noqa: F401
# FR-29：笔记版本历史表
from app.db.models.document_versions import DocumentVersion  # noqa: F401
# FR-30：推送目标与推送流水
from app.db.models.push import PushRecord, PushTarget  # noqa: F401
# FR-34：批量队列批次表
from app.db.models.batches import Batch  # noqa: F401
from app.db.engine import get_engine, Base


def init_db():
    engine = get_engine()

    # 只做“新增表”，不会改动已有表结构；老库升级后旧表/旧数据保持原样
    Base.metadata.create_all(bind=engine)

    # 老库的 documents 表可能缺少知识库扩展列，启动时按需 ALTER TABLE 补齐。
    # 必须放在回填之前：回填会写 key_points / quotes / status。
    from app.db.knowledge_migrations import (
        backfill_document_note_style,
        ensure_documents_compat_columns,
        ensure_knowledge_export_columns,
    )
    ensure_documents_compat_columns(engine)
    ensure_knowledge_export_columns(engine)
    # 老文档没有类型/深度时，从关联任务的参数快照回填；失败保留 NULL。
    backfill_document_note_style(engine)

    # schema 版本登记 + 首次启动回填历史笔记（幂等）
    from app.db.migrations import run_migrations
    return run_migrations()
