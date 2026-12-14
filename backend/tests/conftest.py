"""离线测试环境：把数据库与输出目录指向临时目录，避免污染开发库。

必须在任何 app.* 模块被 import 之前设置环境变量，因此放在 conftest 顶层。
"""
import os
import tempfile
from pathlib import Path

_TMP_ROOT = Path(tempfile.mkdtemp(prefix="bilinote-tests-"))
os.environ["DATABASE_URL"] = f"sqlite:///{_TMP_ROOT / 'bili_note_test.db'}"
os.environ["NOTE_OUTPUT_DIR"] = str(_TMP_ROOT / "note_results")
os.environ["OUT_DIR"] = str(_TMP_ROOT / "screenshots")
os.environ["SQLALCHEMY_ECHO"] = "false"

import pytest  # noqa: E402

import app.db.models.app_meta  # noqa: E402,F401  注册建表元数据
import app.db.models.documents  # noqa: E402,F401
import app.db.models.tasks  # noqa: E402,F401
from app.db import task_dao  # noqa: E402
from app.db.engine import Base, get_engine  # noqa: E402


@pytest.fixture(autouse=True)
def isolated_env(tmp_path, monkeypatch):
    """每个用例：重建全部表 + 独立的 note_results 目录。"""
    Base.metadata.drop_all(bind=get_engine())
    Base.metadata.create_all(bind=get_engine())
    task_dao.clear_sync_cache()

    note_dir = tmp_path / "note_results"
    # 知识库相关用例的 fixture 也会建同名目录，这里允许已存在
    note_dir.mkdir(exist_ok=True)
    monkeypatch.setenv("NOTE_OUTPUT_DIR", str(note_dir))
    monkeypatch.setenv("OUT_DIR", str(tmp_path / "screenshots"))
    yield note_dir
