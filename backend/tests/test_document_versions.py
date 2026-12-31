"""FR-29 版本历史测试：记录 / 触发链 / 回滚 / 级联删除 / 保留策略。"""

import pytest

from app.db import document_dao, version_dao


@pytest.fixture()
def doc(tmp_path, monkeypatch):
    """临时库里的一个文档。"""
    created = document_dao.upsert_document(
        document_id="doc_v1",
        task_id="doc_v1",
        title="版本测试",
        content="第一版内容",
    )
    assert created
    yield created
    document_dao.delete_document("doc_v1")


class TestRecordVersion:
    def test_generation_records_v1(self, doc):
        """生成成功 → v1（经 upsert_document 自动记录）。"""
        versions = version_dao.list_versions("doc_v1")
        assert len(versions) == 1
        assert versions[0]["version_no"] == 1
        assert versions[0]["meta"].get("source") == "generate"

    def test_content_change_records_next(self, doc):
        """内容变化 → v+1；内容不变 → 不刷版本号。"""
        document_dao.upsert_document(document_id="doc_v1", content="第二版内容")
        document_dao.upsert_document(document_id="doc_v1", content="第二版内容")  # 幂等重跑
        nos = [v["version_no"] for v in version_dao.list_versions("doc_v1")]
        assert nos == [2, 1]

    def test_regenerate_meta(self, doc):
        """重新生成带元信息。"""
        document_dao.upsert_document(
            document_id="doc_v1",
            content="第三版",
            version_meta={"source": "regenerate", "model": "deepseek-chat", "extras": "多举例子"},
        )
        v2 = version_dao.get_version("doc_v1", 2)
        assert v2["meta"]["model"] == "deepseek-chat"
        assert v2["meta"]["extras"] == "多举例子"


class TestActivate:
    def test_rollback_creates_new_version(self, doc):
        """回滚 = 旧版内容写为当前 + 新增版本，旧版仍在。"""
        document_dao.upsert_document(document_id="doc_v1", content="第二版内容")
        result = version_dao.activate_version("doc_v1", 1)
        assert result["restored_from"] == 1
        assert result["version_no"] == 3
        # 当前正文已回滚
        from app.db.document_dao import get_document

        current = get_document("doc_v1")
        assert current["content"] == "第一版内容"
        # 三个版本都在，v3 source=rollback
        versions = version_dao.list_versions("doc_v1")
        assert [v["version_no"] for v in versions] == [3, 2, 1]
        assert versions[0]["meta"]["source"] == "rollback"
        # 可再回滚回去
        result2 = version_dao.activate_version("doc_v1", 2)
        assert result2["version_no"] == 4

    def test_activate_missing_version(self, doc):
        assert version_dao.activate_version("doc_v1", 99) is None


class TestKeepPolicy:
    def test_trim_to_keep(self, monkeypatch):
        """超过保留数时最旧版被清理。"""
        monkeypatch.setattr(version_dao, "KEEP", 3)
        for i in range(2, 7):
            version_dao.record_version("doc_trim", f"内容{i}", {"source": "generate"})
        try:
            versions = version_dao.list_versions("doc_trim")
            nos = [v["version_no"] for v in versions]
            assert len(nos) == 3
            # 最旧的两个（v1/v2，内容2/内容3）已被清理
            assert version_dao.get_version("doc_trim", nos[0])["content_md"] == "内容6"
            assert version_dao.get_version("doc_trim", 1) is None
            assert version_dao.get_version("doc_trim", 2) is None
        finally:
            version_dao.delete_versions_of_document("doc_trim")


class TestCascade:
    def test_delete_document_removes_versions(self, tmp_path):
        document_dao.upsert_document(document_id="doc_del", task_id="doc_del", content="A")
        document_dao.upsert_document(document_id="doc_del", content="B")
        assert len(version_dao.list_versions("doc_del")) == 2
        document_dao.delete_document("doc_del")
        assert version_dao.list_versions("doc_del") == []


class TestUpgradeBackfill:
    def test_backfill_v1_for_legacy_documents(self):
        """2.0 升级回填：无版本行的旧文档补记 v1（source=upgrade），幂等。"""
        document_dao.upsert_document(document_id="doc_legacy", task_id="doc_legacy", content="旧正文")
        # 模拟旧文档：先把 upsert 自动记的版本行清掉
        version_dao.delete_versions_of_document("doc_legacy")
        assert version_dao.list_versions("doc_legacy") == []

        count = version_dao.backfill_v1_for_existing_documents()
        assert count >= 1
        versions = version_dao.list_versions("doc_legacy")
        assert [v["version_no"] for v in versions] == [1]
        full = version_dao.get_version("doc_legacy", 1)
        assert full["content_md"] == "旧正文"
        assert full["meta"]["source"] == "upgrade"

        # 幂等：再跑一次不会重复记
        count2 = version_dao.backfill_v1_for_existing_documents()
        assert count2 == 0
        assert len(version_dao.list_versions("doc_legacy")) == 1
        version_dao.delete_versions_of_document("doc_legacy")
