"""Workbench UX P1 预览用 mock 后端（仅验证用，不参与打包）。

为什么需要：本机只装了 Python 3.13，没有后端所需的 3.11 依赖；而前端启动会先探测
/api/sys_check。这个脚本用标准库复刻 8483 上前端实际用到的接口，用来在浏览器里
真实走一遍「提交 → 下载 → 转写 → 总结 → 出稿 / 失败」，并截图验收。

启动：
    MOCK_MODE=full  python3 verification/workbench-ux-p1/mock-backend.py   # 有历史数据
    MOCK_MODE=empty python3 verification/workbench-ux-p1/mock-backend.py   # 历史空白
    MOCK_DELAY=0    ...  # 让任务瞬间完成，便于截「成功」态

提交时的 video_url 含 fail → 该任务 6 秒后失败；含 stall → 该任务显示「疑似卡住」；
其余正常成功。
"""
import json
import os
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

MODE = os.getenv("MOCK_MODE", "full")
FAST = os.getenv("MOCK_DELAY", "1") == "0"
HERE = os.path.dirname(os.path.abspath(__file__))
SHOT_DIR = HERE

MARKDOWN = """# 把长视频拆成能用的知识：一次完整的加工记录

> 来源链接：https://www.bilibili.com/video/BV1xx411c7mD

## 一句话总结

这条视频讲的是如何把 40 分钟的访谈拆成可检索、可复用的卡片，而不是一份看完就忘的长文。

## 核心观点

1. **先切片，再总结**：先按语义切成 5～8 分钟的小段，每段单独出卡。
2. **每张卡必须有结论**：标题写成判断句，正文不超过 5 行。
3. **保留原片时间戳**：回看时能一秒钟跳回原视频。
4. **产物要能继续流动**：卡片进入知识库，供后续检索与写作。

## 关键步骤

| 阶段 | 做什么 | 产出 |
| --- | --- | --- |
| 下载 | 抓音频、封面、字幕 | 本地音频 + 元信息 |
| 转写 | Whisper 分段转写 | 带时间戳的文本 |
| 总结 | 按章节分层摘要 | 章节卡 + 全文总结 |
| 出稿 | 合并截图与时间戳 | Markdown 笔记 |

## 下一步

把这份笔记加入知识库，明天写复盘时直接引用。

> 笔记不是终点，能被再次调用才算完成加工。
"""


def iso(seconds_ago=0):
    return (datetime.now(timezone.utc) - timedelta(seconds=seconds_ago)).isoformat()


def event(seconds_ago, level, phase, message, sub=None):
    return {
        "ts": iso(seconds_ago),
        "level": level,
        "phase": phase,
        "sub": sub,
        "message": message,
    }


DEMO = []          # 本次通过 /api/generate_note 提交的任务
LOCK = threading.RLock()


def seed_workbench():
    if MODE == "empty":
        return [], []
    tasks = [
        {
            "id": "task-running-0001",
            "title": "为什么你的笔记总是记不住",
            "platform": "bilibili",
            "status": "TRANSCRIBING",
            "progress": 42,
            "stage": "转写中",
            "sub": "音频转写 42%",
            "message": "正在转写第 3 段音频",
            "created_at": iso(180),
            "updated_at": iso(3),
            "duration": 1260,
        },
        {
            "id": "task-queued-0002",
            "title": "用 Obsidian 搭建第二大脑",
            "platform": "youtube",
            "status": "PENDING",
            "progress": None,
            "stage": "排队中",
            "message": "任务排队中，马上开始…",
            "created_at": iso(40),
            "updated_at": iso(35),
            "duration": 2400,
        },
        {
            "id": "task-failed-0003",
            "title": "短视频运营的 5 个坑",
            "platform": "douyin",
            "status": "FAILED",
            "progress": None,
            "error_title": "转写失败",
            "error_detail": "音频转写引擎处理失败，可能是显存不足",
            "error_suggestion": "可以复用已下载音频，换 CPU 继续",
            "created_at": iso(60 * 40),
            "updated_at": iso(60 * 39),
            "duration": 95,
        },
        {
            "id": "task-success-0004",
            "title": "产品经理如何写好需求文档",
            "platform": "bilibili",
            "status": "SUCCESS",
            "progress": 100,
            "created_at": iso(60 * 2),
            "updated_at": iso(60 * 2 - 60),
            "document_id": "doc-2",
            "duration": 1260,
        },
        {
            "id": "task-success-0005",
            "title": "短视频运营的 5 个坑",
            "platform": "kuaishou",
            "status": "SUCCESS",
            "progress": 100,
            "created_at": iso(60 * 60 * 26),
            "updated_at": iso(60 * 60 * 25),
            "document_id": "doc-3",
            "duration": 360,
        },
    ]
    documents = [
        {
            "id": "doc-1",
            "task_id": "task-success-0004",
            "title": "把长视频拆成能用的知识：一次完整的加工记录",
            "platform": "bilibili",
            "content": MARKDOWN,
            "summary": "从下载、转写到出稿，一条 40 分钟访谈如何变成可检索的卡片。",
            "duration": 1832,
            "created_at": iso(600),
            "favorite": True,
            "model_name": "deepseek-chat",
            "provider_id": "provider-1",
            "note_style_type": "general",
            "note_depth": "brief",
            "tags": ["知识管理", "笔记"],
            "segments": [
                {"start": 0, "end": 12, "text": "今天想聊聊笔记为什么记不住。"},
                {"start": 12, "end": 30, "text": "问题通常不在记录，而在没有加工。"},
            ],
        },
        {
            "id": "doc-2",
            "task_id": "task-success-0004",
            "title": "产品经理如何写好需求文档",
            "platform": "bilibili",
            "content": MARKDOWN,
            "summary": "需求背景、目标、方案要点与风险，一份可直接套用的 PRD 结构。",
            "duration": 1260,
            "created_at": iso(60 * 60 * 2),
            "favorite": False,
            "model_name": "deepseek-chat",
            "provider_id": "provider-1",
            "note_style_type": "decision",
            "note_depth": "standard",
            "tags": ["产品", "PRD"],
            "segments": [],
        },
        {
            "id": "doc-3",
            "task_id": "task-success-0005",
            "title": "短视频运营的 5 个坑",
            "platform": "kuaishou",
            "content": MARKDOWN,
            "summary": "定位、钩子、完播率、评论区与数据复盘，五个最常见的问题。",
            "duration": 360,
            "created_at": iso(60 * 60 * 26),
            "favorite": False,
            "model_name": "qwen-plus",
            "provider_id": "provider-2",
            "note_style_type": "article",
            "note_depth": "brief",
            "tags": ["运营"],
            "segments": [],
        },
    ]
    return tasks, documents


SEED_TASKS, SEED_DOCUMENTS = seed_workbench()

PHASE_PLAN_SUCCESS = [
    (0, "DOWNLOADING", 25, "下载中", "正在下载音视频…"),
    (3, "TRANSCRIBING", 55, "转写中", "正在转写文字…"),
    (6, "SUMMARIZING", None, "总结中", "正在总结内容…"),
    (9, "SUCCESS", 100, "已完成", "笔记已生成"),
]

PHASE_PLAN_FAIL = [
    (0, "DOWNLOADING", 30, "下载中", "正在下载音视频…"),
    (2, "TRANSCRIBING", 70, "转写中", "正在转写文字…"),
    (5, "FAILED", None, "已失败", "音频转写失败"),
]


def demo_mode(url):
    value = str(url or "").lower()
    if "fail" in value:
        return "fail"
    if "stall" in value:
        return "stall"
    return "success"


def build_demo_events(record, elapsed):
    phase = record["phase"]
    ago = max(1, int(elapsed))
    base = [
        event(ago + 1, "info", "PENDING", "任务已创建，排队等待执行"),
        event(ago, "progress", "PARSING", "正在解析链接与视频信息"),
    ]
    if record["mode"] == "fail":
        base += [
            event(ago - 1, "progress", "DOWNLOADING", "正在下载音频"),
            event(ago - 2, "progress", "TRANSCRIBING", "开始转写音频（共 3 段）"),
            event(ago - 3, "error", "TRANSCRIBING", "第 3 段转写失败：显存不足"),
        ]
        return base
    if phase in ("DOWNLOADING", "PARSING"):
        return base + [event(ago - 1, "progress", "DOWNLOADING", "正在下载音视频…")]
    if phase == "TRANSCRIBING":
        return base + [
            event(ago - 1, "progress", "DOWNLOADING", "音频下载完成"),
            event(ago - 2, "progress", "TRANSCRIBING", "正在转写文字…"),
        ]
    if phase == "SUMMARIZING":
        return base + [
            event(ago - 1, "progress", "TRANSCRIBING", "转写完成，共 128 段"),
            event(ago - 2, "progress", "SUMMARIZING", "正在总结内容…"),
        ]
    return base + [
        event(ago - 1, "progress", "TRANSCRIBING", "转写完成，共 128 段"),
        event(ago - 2, "progress", "SUMMARIZING", "正在总结内容…"),
        event(ago - 3, "success", "SAVING", "笔记已保存"),
    ]


def demo_status(task_id):
    with LOCK:
        record = next((item for item in DEMO if item["id"] == task_id), None)
    if not record:
        return None
    elapsed = time.time() - record["created_at"]
    if FAST:
        elapsed += 100
    plan = PHASE_PLAN_FAIL if record["mode"] == "fail" else PHASE_PLAN_SUCCESS

    if record["mode"] == "stall":
        phase, progress, stage, message = "TRANSCRIBING", 45, "转写中", "正在转写文字…"
        last_progress_at = iso(600)  # 10 分钟没动静 → 前端判定卡住
    else:
        phase, progress, stage, message = plan[-1][1], plan[-1][2], plan[-1][3], plan[-1][4]
        for seconds, p, pct, st, msg in plan:
            if elapsed >= seconds:
                phase, progress, stage, message = p, pct, st, msg
        last_progress_at = iso(0)

    record.update({"phase": phase, "stage": stage})
    payload = {
        "status": phase,
        "task_id": task_id,
        "sub": stage,
        "progress": progress,
        "message": message,
        "events": build_demo_events(record, elapsed),
        "updated_at": iso(0),
        "last_progress_at": last_progress_at,
        "is_stalled": record["mode"] == "stall",
        "phase": phase,
        "artifacts": {
            "audio": phase not in ("PENDING", "PARSING"),
            "transcript": phase in ("SUMMARIZING", "SUCCESS", "FAILED"),
            "transcript_segments": 128 if phase in ("SUMMARIZING", "SUCCESS", "FAILED") else 0,
            "chapters": 3 if phase in ("SUMMARIZING", "SUCCESS") else 0,
            "draft": phase == "SUCCESS",
            "result": phase == "SUCCESS",
        },
        "media_type": "video",
    }
    if phase == "FAILED":
        payload.update(
            {
                "code": "llm_rate_limited",
                "title": "模型接口被限流",
                "detail": "短时间内请求过多（HTTP 429），免费模型更容易触发",
                "suggestion": "可以复用已转写内容继续，或稍等一分钟再重试",
            }
        )
    if phase == "SUCCESS":
        payload["result"] = {
            "markdown": MARKDOWN,
            "media_type": "video",
            "audio_meta": {
                "title": record["title"],
                "duration": 1832,
                "platform": record["platform"],
                "cover_url": "",
                "file_path": f"uploads/{task_id}.mp3",
                "video_id": "BV1xx411c7mD",
                "raw_info": None,
            },
            "transcript": {
                "full_text": "今天我们聊笔记为什么记不住。",
                "language": "zh",
                "raw": None,
                "segments": [
                    {"start": 0, "end": 12, "text": "今天想聊聊笔记为什么记不住。"},
                    {"start": 12, "end": 30, "text": "问题通常不在记录，而在没有加工。"},
                ],
            },
        }
    return payload


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    def _send(self, status, payload=None, content_type="application/json; charset=utf-8", raw=None):
        body = raw if raw is not None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _ok(self, data=None, msg="ok"):
        self._send(200, {"code": 0, "msg": msg, "data": data})

    def _page(self, items, query, default_size=12):
        page = int(query.get("page", ["1"])[0])
        size = int(query.get("page_size", [str(default_size)])[0])
        start = (page - 1) * size
        return {"items": items[start:start + size], "total": len(items), "page": page, "page_size": size}

    @staticmethod
    def _refresh_active(items):
        """进行中的种子任务每次返回都刷新心跳，避免演示数据一会儿就「卡住」。"""
        active = {"PENDING", "QUEUED", "RUNNING", "PARSING", "DOWNLOADING", "TRANSCRIBING", "SUMMARIZING", "SAVING"}
        for item in items:
            if str(item.get("status", "")).upper() in active:
                item["updated_at"] = iso(2)
        return items

    def do_OPTIONS(self):
        self._send(204, raw=b"")

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)

        if path == "/api/sys_check":
            return self._ok({"status": "ok"})
        if path == "/api/sys_health":
            return self._ok({
                "backend": "ok", "ffmpeg": "ok", "db": "ok",
                "whisper_model": {"size": "small", "type": "fast-whisper", "downloaded": True, "checked": True},
            })
        if path == "/api/model_list":
            return self._ok([
                {"id": "m1", "provider_id": "provider-1", "model_name": "deepseek-chat"},
                {"id": "m2", "provider_id": "provider-2", "model_name": "qwen-plus"},
            ])
        if path == "/api/get_all_providers":
            return self._ok([
                {"id": "provider-1", "name": "DeepSeek", "type": "openai", "baseUrl": "", "apiKey": "", "logo": "", "enabled": 1},
                {"id": "provider-2", "name": "Qwen", "type": "openai", "baseUrl": "", "apiKey": "", "logo": "", "enabled": 1},
            ])
        if path == "/api/system_capabilities":
            return self._ok({
                "device": {"device": "cpu", "reason": "未检测到可用 NVIDIA 显卡，本次使用 CPU 转写"},
                "capabilities": {
                    "ok": False,
                    "reason": "未检测到可用 NVIDIA 显卡",
                    "reason_code": "no_cuda_device",
                    "gpu_name": None,
                    "vram_mb": None,
                    "missing": [],
                    "checked_paths": [],
                },
            })
        if path == "/api/transcriber_config":
            return self._ok({"transcriber_type": "fast-whisper", "whisper_model": "small", "device": "cpu"})
        if path == "/api/tasks/batch_status":
            ids = (query.get("task_ids", [""])[0] or "").split(",")
            items = []
            for item in SEED_TASKS:
                if item["id"] in ids:
                    items.append(item)
            with LOCK:
                demos = list(DEMO)
            for record in demos:
                if record["id"] in ids:
                    status = demo_status(record["id"]) or {}
                    items.append({
                        "id": record["id"],
                        "title": record["title"],
                        "platform": record["platform"],
                        "status": status.get("status"),
                        "progress": status.get("progress"),
                        "stage": status.get("sub"),
                        "message": status.get("message"),
                        "created_at": iso(int(time.time() - record["created_at"])),
                        "updated_at": iso(0),
                        "document_id": f"doc-{record['id']}" if status.get("status") == "SUCCESS" else None,
                    })
            return self._ok(self._refresh_active(items))
        if path == "/api/tasks":
            items = list(SEED_TASKS)
            with LOCK:
                for record in DEMO:
                    status = demo_status(record["id"]) or {}
                    items.insert(0, {
                        "id": record["id"],
                        "title": record["title"],
                        "platform": record["platform"],
                        "status": status.get("status"),
                        "progress": status.get("progress"),
                        "stage": status.get("sub"),
                        "message": status.get("message"),
                        "error_title": status.get("title"),
                        "error_detail": status.get("detail"),
                        "error_suggestion": status.get("suggestion"),
                        "created_at": iso(int(time.time() - record["created_at"])),
                        "updated_at": iso(0),
                        "document_id": f"doc-{record['id']}" if status.get("status") == "SUCCESS" else None,
                    })
            keyword = (query.get("keyword", [""])[0] or "").lower()
            if keyword:
                items = [t for t in items if keyword in str(t.get("title", "")).lower()]
            return self._ok(self._page(self._refresh_active(items), query, default_size=50))
        if path.startswith("/api/tasks/"):
            task_id = path.split("/")[3]
            for item in SEED_TASKS:
                if item["id"] == task_id:
                    return self._ok(item)
            status = demo_status(task_id)
            if status:
                return self._ok(status)
            return self._send(404, {"detail": "Task not found"})
        if path == "/api/documents":
            items = list(SEED_DOCUMENTS)
            keyword = (query.get("keyword", [""])[0] or "").lower()
            if keyword:
                items = [
                    d for d in items
                    if keyword in d["title"].lower() or keyword in d.get("summary", "").lower()
                ]
            return self._ok(self._page(items, query))
        if path.startswith("/api/documents/"):
            doc_id = path.split("/")[3]
            for doc in SEED_DOCUMENTS:
                if doc["id"] == doc_id:
                    return self._ok(doc)
            with LOCK:
                for record in DEMO:
                    if f"doc-{record['id']}" == doc_id:
                        return self._ok({
                            "id": doc_id,
                            "task_id": record["id"],
                            "title": record["title"],
                            "platform": record["platform"],
                            "content": MARKDOWN,
                            "summary": "刚生成的笔记",
                            "created_at": iso(0),
                            "segments": [],
                            "tags": [],
                        })
            return self._send(404, {"detail": "Document not found"})
        if path == "/api/knowledge/config":
            return self._ok({
                "enabled": True,
                "vault_path": "/tmp/obsidian-vault",
                "target_folder": "BiliNote/Inbox",
                "auto_export": True,
                "webhook_enabled": False,
                "webhook_url": "",
                "daily_brief_time": "21:30",
                "weekly_review_day": 6,
                "weekly_review_time": "20:00",
            })
        if path == "/api/knowledge/exports":
            return self._ok([])
        if path == "/api/knowledge/briefing":
            return self._ok(None)
        if path == "/api/chat/status":
            return self._ok({"indexed": True, "status": "indexed"})
        if path.startswith("/api/task_stream/"):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if path.startswith("/api/task_status/"):
            task_id = path.split("/")[-1]
            status = demo_status(task_id)
            if status:
                return self._ok(status)
            return self._ok({"status": "PENDING", "task_id": task_id, "message": "任务排队中"})
        return self._send(404, {"detail": "Not Found"})

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length) or b"{}") if length else {}

        if path == "/api/generate_note":
            task_id = str(uuid.uuid4())
            task_id = f"task-demo-{task_id[:8]}"
            platform = body.get("platform", "bilibili")
            url = body.get("video_url", "")
            mode = demo_mode(url)
            title = {
                "fail": "这条会失败：模型接口被限流",
                "stall": "这条会卡住：转写长时间没有进展",
            }.get(mode, "演示：把长视频拆成能用的知识")
            with LOCK:
                DEMO.insert(0, {
                    "id": task_id,
                    "title": title,
                    "platform": platform,
                    "mode": mode,
                    "created_at": time.time(),
                    "age": 0,
                    "phase": "PENDING",
                    "stage": "排队中",
                })
            return self._ok({"task_id": task_id})
        if path == "/api/knowledge/export" or path.startswith("/api/knowledge/export/"):
            document_id = path.rstrip("/").split("/")[-1]
            return self._ok(
                {
                    "id": str(uuid.uuid4()),
                    "document_id": document_id,
                    "file_path": f"/tmp/obsidian-vault/BiliNote/Inbox/{document_id}.md",
                    "status": "success",
                    "exported_at": iso(0),
                },
                msg="已导出到 Obsidian",
            )
        if path.startswith("/api/tasks/") and (path.endswith("/cancel") or path.endswith("/retry")):
            return self._ok({"ok": True})
        if path == "/api/delete_task":
            return self._ok({"deleted": True})
        if path == "/api/chat/index":
            return self._ok({"status": "indexed"})
        if path == "/api/chat/ask":
            return self._ok({"answer": "这是 mock 后端的示例回答。", "sources": []})
        return self._send(404, {"detail": "Not Found"})

    def do_PATCH(self):
        parsed = urlparse(self.path)
        if parsed.path.startswith("/api/documents/"):
            doc_id = parsed.path.split("/")[3]
            for doc in SEED_DOCUMENTS:
                if doc["id"] == doc_id:
                    length = int(self.headers.get("Content-Length") or 0)
                    body = json.loads(self.rfile.read(length) or b"{}") if length else {}
                    if "favorite" in body:
                        doc["favorite"] = bool(body["favorite"])
                    return self._ok(doc)
            return self._send(404, {"detail": "Document not found"})
        return self._send(404, {"detail": "Not Found"})

    def do_DELETE(self):
        parsed = urlparse(self.path)
        path = parsed.path
        if path.startswith("/api/tasks/"):
            task_id = path.split("/")[3]
            SEED_TASKS[:] = [t for t in SEED_TASKS if t["id"] != task_id]
            with LOCK:
                DEMO[:] = [t for t in DEMO if t["id"] != task_id]
            return self._ok({"deleted": True})
        if path.startswith("/api/documents/"):
            doc_id = path.split("/")[3]
            SEED_DOCUMENTS[:] = [d for d in SEED_DOCUMENTS if d["id"] != doc_id]
            return self._ok({"deleted": True})
        return self._send(404, {"detail": "Not Found"})


if __name__ == "__main__":
    server = ThreadingHTTPServer(("127.0.0.1", 8483), Handler)
    print(f"mock backend listening on 8483 (mode={MODE}, fast={FAST})", flush=True)
    server.serve_forever()
