"""临时 mock 后端：仅用于前端工作台预览（/api/tasks、/api/documents 契约）。

启动：python3 preview/mock-workspace-backend.py
真实后端合并工作台接口后请停掉本脚本，改由 backend/ 提供 8483。
"""
import json
import re
import uuid
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

PNG_1X1 = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000d49444154789c6360000002000154a24f5f0000000049454e44ae426082"
)

now = datetime.now(timezone.utc)


def iso(minutes_ago=0, seconds_ago=0):
    return (now - timedelta(minutes=minutes_ago, seconds=seconds_ago)).isoformat()


SAMPLE_MARKDOWN = """# 深入浅出 Transformer：从注意力机制到工程落地

> 来源链接：https://www.bilibili.com/video/BV1xx411c7mD

## 一、为什么需要注意力机制

传统的 RNN 在长序列上存在**信息衰减**问题，注意力机制让模型可以并行地关注任意位置。

- 自注意力：序列内部元素互相关注
- 交叉注意力：解码器关注编码器输出
- 多头注意力：从不同子空间捕捉特征

## 二、核心公式

```python
def scaled_dot_product_attention(q, k, v):
    scores = q @ k.transpose(-2, -1) / (q.size(-1) ** 0.5)
    weights = scores.softmax(dim=-1)
    return weights @ v
```

## 三、工程落地要点

| 阶段 | 关键点 | 常见问题 |
| --- | --- | --- |
| 训练 | 混合精度 | 梯度溢出 |
| 推理 | KV Cache | 显存占用 |
| 部署 | 量化 | 精度损失 |

## 四、总结

1. 注意力是 Transformer 的核心
2. 工程落地需要关注显存与吞吐
3. 小步快跑，持续评测

> 一句话总结：理解注意力，就理解了现代大模型的半边天。
"""

DOC_2 = """# 产品经理如何写好需求文档

## 需求背景
用户在新手引导阶段流失率高达 45%，需要通过更清晰的任务引导降低理解成本。

## 目标
- 新手 7 日留存提升 5%
- 引导完成率提升到 80%

## 方案要点
1. 分步引导，每步只讲一件事
2. 提供跳过与回看
3. 用真实数据做验收

## 风险
- 引导过长导致反感
- 埋点缺失无法评估
"""

DOC_3 = """# 短视频运营的 5 个坑

## 1. 只追热点不做定位
## 2. 开头 3 秒没有钩子
## 3. 完播率低却只改标题
## 4. 不重视评论区运营
## 5. 数据复盘只看播放量
"""

TASKS = [
    {
        "id": "task-running-0001",
        "title": "深入浅出 Transformer：从注意力机制到工程落地",
        "platform": "bilibili",
        "status": "TRANSCRIBING",
        "sub": "正在转写音频…",
        "stage": "转写文字",
        "progress": 42,
        "message": "正在转写第 12/28 段音频",
        "cover_url": "https://example.com/cover1.jpg",
        "video_url": "https://www.bilibili.com/video/BV1xx411c7mD",
        "duration": 1832,
        "created_at": iso(minutes_ago=5),
        "updated_at": iso(seconds_ago=20),
        "document_id": "doc-1",
        "chapters": [
            {"index": 3, "total": 8, "title": "第三章 · 工程落地要点", "status": "running", "progress": 64}
        ],
        "events": [
            {"ts": iso(minutes_ago=5), "level": "info", "message": "开始解析视频链接"},
            {"ts": iso(minutes_ago=4), "level": "success", "message": "音频下载完成"},
            {"ts": iso(minutes_ago=3), "level": "progress", "message": "转写进度 42%"},
        ],
    },
    {
        "id": "task-queued-0002",
        "title": "Rust 异步编程入门：从 Future 到 Tokio",
        "platform": "youtube",
        "status": "PENDING",
        "stage": "排队中",
        "progress": None,
        "message": "任务排队中，马上开始…",
        "cover_url": "https://example.com/cover2.jpg",
        "video_url": "https://www.youtube.com/watch?v=demo",
        "duration": 2400,
        "created_at": iso(minutes_ago=1),
        "updated_at": iso(minutes_ago=1),
    },
    {
        "id": "task-failed-0003",
        "title": "短视频运营的 5 个坑",
        "platform": "douyin",
        "status": "FAILED",
        "progress": None,
        "error_title": "转写失败",
        "error_detail": "音频下载超时，可能是网络不稳定",
        "error_suggestion": "检查网络后重试，或在设置中切换在线转写引擎",
        "created_at": iso(minutes_ago=40),
        "updated_at": iso(minutes_ago=35),
        "duration": 95,
    },
    {
        "id": "task-success-0004",
        "title": "产品经理如何写好需求文档",
        "platform": "bilibili",
        "status": "SUCCESS",
        "progress": 100,
        "created_at": iso(minutes_ago=120),
        "updated_at": iso(minutes_ago=110),
        "document_id": "doc-2",
        "duration": 1260,
    },
    {
        "id": "task-success-0005",
        "title": "短视频运营的 5 个坑",
        "platform": "kuaishou",
        "status": "SUCCESS",
        "progress": 100,
        "created_at": iso(minutes_ago=60 * 26),
        "updated_at": iso(minutes_ago=60 * 25),
        "document_id": "doc-3",
        "duration": 360,
    },
]

DOCUMENTS = [
    {
        "id": "doc-1",
        "title": "深入浅出 Transformer：从注意力机制到工程落地",
        "platform": "bilibili",
        "content": SAMPLE_MARKDOWN,
        "summary": "从自注意力、多头注意力讲到 KV Cache 与量化部署，附核心公式和工程对照表。",
        "cover_url": "https://example.com/cover1.jpg",
        "video_url": "https://www.bilibili.com/video/BV1xx411c7mD",
        "duration": 1832,
        "created_at": iso(minutes_ago=5),
        "favorite": True,
        "model_name": "deepseek-chat",
        "provider_id": "provider-1",
        "style": "minimal",
        "tags": ["深度学习", "Transformer"],
        "segments": [
            {"start": 0, "end": 12, "text": "大家好，今天我们来聊 Transformer。"},
            {"start": 12, "end": 30, "text": "首先看自注意力机制到底解决了什么问题。"},
            {"start": 30, "end": 55, "text": "简单来说，它让每个位置都能直接看到全序列。"},
            {"start": 55, "end": 80, "text": "接下来我们把公式拆开一步步推导。"},
        ],
    },
    {
        "id": "doc-2",
        "title": "产品经理如何写好需求文档",
        "platform": "bilibili",
        "content": DOC_2,
        "summary": "需求背景、目标、方案要点与风险，一份可直接套用的 PRD 结构。",
        "cover_url": "https://example.com/cover2.jpg",
        "video_url": "https://www.bilibili.com/video/BV1yy411c7mE",
        "duration": 1260,
        "created_at": iso(minutes_ago=120),
        "favorite": False,
        "model_name": "deepseek-chat",
        "provider_id": "provider-1",
        "style": "detailed",
        "tags": ["产品", "PRD"],
        "segments": [
            {"start": 0, "end": 20, "text": "写需求文档最重要的不是说清楚功能，而是说清楚问题。"},
            {"start": 20, "end": 50, "text": "先讲背景，再讲目标和验收标准。"},
        ],
    },
    {
        "id": "doc-3",
        "title": "短视频运营的 5 个坑",
        "platform": "kuaishou",
        "content": DOC_3,
        "summary": "定位、钩子、完播率、评论区与数据复盘，五个最常见的问题。",
        "duration": 360,
        "created_at": iso(minutes_ago=60 * 26),
        "favorite": False,
        "model_name": "qwen-plus",
        "provider_id": "provider-2",
        "style": "xiaohongshu",
        "tags": ["运营", "短视频"],
        "segments": [],
    },
]

NEW_TASKS = []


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

    def _page(self, items, query):
        page = int(query.get("page", ["1"])[0])
        size = int(query.get("page_size", ["12"])[0])
        start = (page - 1) * size
        return {"items": items[start:start + size], "total": len(items), "page": page, "page_size": size}

    def do_OPTIONS(self):
        self._send(204, raw=b"")

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)

        if path == "/api/sys_check":
            return self._ok()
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
        if path == "/api/tasks":
            items = NEW_TASKS + TASKS
            keyword = (query.get("keyword", [""])[0] or "").lower()
            platform = query.get("platform", [""])[0]
            status = query.get("status", [""])[0]
            if keyword:
                items = [t for t in items if keyword in t["title"].lower()]
            if platform:
                items = [t for t in items if t["platform"] == platform]
            if status:
                items = [t for t in items if t["status"] == status]
            return self._ok(self._page(items, query))
        if path == "/api/tasks/batch_status":
            ids = (query.get("task_ids", [""])[0] or "").split(",")
            result = []
            for item in NEW_TASKS + TASKS:
                if item["id"] not in ids:
                    continue
                if item["id"] in [t["id"] for t in NEW_TASKS]:
                    item = dict(item)
                    item["status"] = "RUNNING"
                    item["progress"] = 18
                    item["stage"] = "解析链接"
                    item["sub"] = "正在解析视频信息…"
                    item["message"] = "正在读取视频元信息"
                result.append(item)
            return self._ok(result)
        if path.startswith("/api/tasks/"):
            task_id = path.split("/")[3]
            if task_id == "batch_status":
                return self._ok([])
            for item in NEW_TASKS + TASKS:
                if item["id"] == task_id:
                    return self._ok(item)
            return self._send(404, {"detail": "Task not found"})
        if path == "/api/documents":
            items = list(DOCUMENTS)
            keyword = (query.get("keyword", [""])[0] or "").lower()
            platform = query.get("platform", [""])[0]
            favorite = query.get("favorite", [""])[0].lower()
            if keyword:
                items = [
                    d for d in items
                    if keyword in d["title"].lower() or keyword in d.get("summary", "").lower()
                ]
            if platform:
                items = [d for d in items if d["platform"] == platform]
            if favorite in ("true", "1"):
                items = [d for d in items if d.get("favorite")]
            return self._ok(self._page(items, query))
        if path.startswith("/api/documents/"):
            doc_id = path.split("/")[3]
            for doc in DOCUMENTS:
                if doc["id"] == doc_id:
                    return self._ok(doc)
            return self._send(404, {"detail": "Document not found"})
        if path == "/api/image_proxy":
            return self._send(200, raw=PNG_1X1, content_type="image/png")
        if path.startswith("/api/task_stream/"):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if path == "/api/chat/status":
            return self._ok({"indexed": True, "status": "indexed"})
        if path.startswith("/api/task_status/"):
            return self._ok({"status": "PENDING", "task_id": path.split("/")[-1]})
        return self._send(404, {"detail": "Not Found"})

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length) or b"{}") if length else {}

        if path == "/api/generate_note":
            task_id = str(uuid.uuid4())
            platform = body.get("platform", "bilibili")
            url = body.get("video_url", "")
            NEW_TASKS.insert(0, {
                "id": task_id,
                "title": "新提交的视频任务",
                "platform": platform,
                "status": "PENDING",
                "stage": "排队中",
                "progress": None,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "updated_at": datetime.now(timezone.utc).isoformat(),
                "video_url": url,
            })
            return self._ok({"task_id": task_id})
        if re.match(r"^/api/tasks/([^/]+)/(cancel|retry)$", path):
            return self._ok({"ok": True})
        if path == "/api/chat/index":
            return self._ok({"status": "indexed"})
        if path == "/api/chat/ask":
            return self._ok({"answer": "这是 mock 后端的示例回答。", "sources": []})
        return self._send(404, {"detail": "Not Found"})

    def do_PATCH(self):
        parsed = urlparse(self.path)
        if parsed.path.startswith("/api/documents/"):
            doc_id = parsed.path.split("/")[3]
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length) or b"{}") if length else {}
            for doc in DOCUMENTS:
                if doc["id"] == doc_id:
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
            TASKS[:] = [t for t in TASKS if t["id"] != task_id]
            NEW_TASKS[:] = [t for t in NEW_TASKS if t["id"] != task_id]
            return self._ok({"deleted": True})
        if path.startswith("/api/documents/"):
            doc_id = path.split("/")[3]
            DOCUMENTS[:] = [d for d in DOCUMENTS if d["id"] != doc_id]
            return self._ok({"deleted": True})
        return self._send(404, {"detail": "Not Found"})


if __name__ == "__main__":
    server = ThreadingHTTPServer(("127.0.0.1", 8483), Handler)
    print("mock backend listening on 8483", flush=True)
    server.serve_forever()
