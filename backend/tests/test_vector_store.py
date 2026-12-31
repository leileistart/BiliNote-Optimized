"""向量索引子进程隔离测试。

背景：主进程内 onnxruntime（chromadb 默认 ONNX embedding）与下载器原生 DLL
冲突，笔记生成成功后 index_task 时段错误带走整个后端（faulthandler 取证）。
修复：index_task_safe 用子进程隔离；这里验证调用形态与崩溃容错。
"""

import json
import os

from app.services import vector_store


class TestIndexTaskSafe:
    def test_uses_subprocess_worker(self, monkeypatch):
        """源码运行必须以 python -m app.services.vector_index_worker 子进程执行。"""
        import subprocess as sp

        seen = {}

        def fake_run(cmd, **kw):
            seen["cmd"] = cmd
            seen["kw"] = kw

            class P:
                returncode = 0
                stdout = ""
                stderr = ""

            return P()

        monkeypatch.setattr(sp, "run", fake_run)
        monkeypatch.setattr(vector_store.sys, "frozen", False, raising=False)
        assert vector_store.index_task_safe("t1") is True
        cmd = seen["cmd"]
        assert cmd[-1] == "t1"
        assert "-m" in cmd
        assert "app.services.vector_index_worker" in cmd
        # 必须切到 backend 根目录跑（保证 -m 能找到 app 包）
        assert os.path.basename(seen["kw"]["cwd"]) == "backend"

    def test_crash_does_not_raise(self, monkeypatch):
        """子进程段错误（returncode≠0）→ 返回 False，绝不把崩溃抛回主流程。"""
        import subprocess as sp

        class P:
            returncode = -11  # 段错误信号
            stdout = ""
            stderr = "Windows fatal exception: access violation"

        monkeypatch.setattr(sp, "run", lambda cmd, **kw: P())
        monkeypatch.setattr(vector_store.sys, "frozen", False, raising=False)
        assert vector_store.index_task_safe("t2") is False

    def test_timeout_does_not_raise(self, monkeypatch):
        import subprocess as sp

        def boom(cmd, **kw):
            raise sp.TimeoutExpired(cmd, 300)

        monkeypatch.setattr(sp, "run", boom)
        monkeypatch.setattr(vector_store.sys, "frozen", False, raising=False)
        assert vector_store.index_task_safe("t3") is False


class TestWorkerEndToEnd:
    def test_worker_indexes_note_in_subprocess(self, tmp_path, monkeypatch):
        """端到端：造一个笔记 json，真实子进程跑 worker，验证 collection 落盘。

        裸子进程内 onnxruntime 加载正常（2026-12-31 实测），此用例同时回归
        「索引真的写进 vector_db」。
        """
        import subprocess as sp
        import sys as _sys

        task_id = "vec_e2e_test"
        note = {
            "markdown": "## 一、概述\n\n" + "这是一段足够长的测试内容，用于超过 30 字的最小块阈值。" * 5,
            "transcript": {"segments": [
                {"start": float(i), "end": float(i + 1), "text": f"第{i}句测试文本"}
                for i in range(20)
            ]},
            "audio_meta": {"title": "端到端索引测试", "platform": "bilibili",
                           "raw_info": {"uploader": "tester"}},
        }
        note_path = tmp_path / f"{task_id}.json"
        note_path.write_text(json.dumps(note, ensure_ascii=False), encoding="utf-8")

        env = {**os.environ,
               "NOTE_OUTPUT_DIR": str(tmp_path),
               "VECTOR_DB_DIR": str(tmp_path / "vector_db")}
        backend_root = os.path.abspath(os.path.join(
            os.path.dirname(os.path.abspath(vector_store.__file__)), "..", ".."))
        proc = sp.run(
            [_sys.executable, "-m", "app.services.vector_index_worker", task_id],
            cwd=backend_root, env=env, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=300,
        )
        assert proc.returncode == 0, f"worker 崩溃: {proc.stderr[-500:]}"


        # 主进程只读校验落盘结果（独立 vector_db 目录，不碰运行库）
        import chromadb
        client = chromadb.PersistentClient(path=str(tmp_path / "vector_db"))
        col = client.get_collection(task_id)
        assert col.count() > 0
        metas = col.get(where={"source_type": "meta"})
        assert len(metas["ids"]) == 1
        # 清理
        client.delete_collection(task_id)
