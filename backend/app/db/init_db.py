from app.db.models.models import Model
from app.db.models.providers import Provider
from app.db.models.video_tasks import VideoTask
# 知识库相关表（配置 / documents / 导出记录）；导入后 create_all 才会建表
from app.db.models.knowledge import Document, KnowledgeConfig, KnowledgeExport  # noqa: F401
from app.db.engine import get_engine, Base

def init_db():
    engine = get_engine()

    Base.metadata.create_all(bind=engine)