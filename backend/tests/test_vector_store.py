"""向量索引子进程隔离测试。

背景：主进程内 onnxruntime（chromadb 默认 ONNX embedding）与下载器原生 DLL
冲突，笔记生成成功后 index_task 时段错误带走整个后端（faulthandler 取证）。
修复：index_task_safe（vector_index_runner，不依赖 chromadb）用子进程隔离。

注意：本文件刻意不在 pytest 主进程 import chromadb —— 那会提前加载原生库
污染后续测试（DLL 冲突同类问题）。落盘校验也用子进程完成。
"""

import json
import os

from app.services import vector_index_runner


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
        monkeypatch.setattr(vector_index_runner.sys, "frozen", False, raising=False)
        assert vector_index_runner.index_task_safe("t1") is True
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
        monkeypatch.setattr(vector_index_runner.sys, "frozen", False, raising=False)
        assert vector_index_runner.index_task_safe("t2") is False

    def test_timeout_does_not_raise(self, monkeypatch):
        import subprocess as sp

        def boom(cmd, **kw):
            raise sp.TimeoutExpired(cmd, 300)

        monkeypatch.setattr(sp, "run", boom)
        monkeypatch.setattr(vector_index_runner.sys, "frozen", False, raising=False)
        assert vector_index_runner.index_task_safe("t3") is False


class TestWorkerEndToEnd:
    def test_worker_indexes_note_in_subprocess(self, tmp_path):
        """端到端：造一个笔记 json，真实子进程跑 worker 索引 + 子进程校验落盘。

        裸子进程内 onnxruntime 加载正常（2026-12-31 实测），此用例回归
        「索引真的写进 vector_db」，且全程不在 pytest 主进程加载 chromadb。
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
            os.path.dirname(os.path.abspath(vector_index_runner.__file__)), "..", ".."))

        proc = sp.run(
            [_sys.executable, "-m", "app.services.vector_index_worker", task_id],
            cwd=backend_root, env=env, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=300,
        )
        assert proc.returncode == 0, f"worker 崩溃: {proc.stderr[-500:]}"

        # 子进程校验落盘（pytest 主进程不加载 chromadb）
        verify = sp.run(
            [_sys.executable, "-c",
             "import chromadb, sys\n"
             "c = chromadb.PersistentClient(path=sys.argv[1])\n"
             "col = c.get_collection(sys.argv[2])\n"
             "assert col.count() > 0, 'collection 为空'\n"
             "meta = col.get(where={'source_type': 'meta'})\n"
             "assert len(meta['ids']) == 1, 'meta chunk 缺失'\n"
             "print('OK', col.count())",
             str(tmp_path / "vector_db"), task_id],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
        )
        assert verify.returncode == 0, f"落盘校验失败: {verify.stderr[-500:]}"
