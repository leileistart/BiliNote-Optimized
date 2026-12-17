"""笔记阅读 P1 预览用 mock 后端（仅验证用，不参与打包）。

复刻前端启动、笔记库详情页实际用到的接口，并提供几篇不同形态的笔记：
    /library/doc-long      长文 + 多级标题 + 代码块 + 表格 + 3 张截图
    /library/doc-noshot    长文，无截图
    /library/doc-many      6 张截图，用于灯箱翻页
    /library/doc-broken    图片 404 + 截图生成失败占位
    /library/doc-missing   不存在的笔记，用于读取失败降级

截图由 /static/screenshots/... 动态生成 SVG，不依赖本机图片文件。

启动：
    python3 verification/note-reading-p1/mock-backend.py
"""
import hashlib
import json
import os
import time
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse


def iso(seconds_ago=0):
    return (datetime.now(timezone.utc) - timedelta(seconds=seconds_ago)).isoformat()


VIDEO = "https://www.bilibili.com/video/BV1xx411c7mD"


def ts(label, seconds):
    return f"[原片 @ {label}]({VIDEO}?t={seconds})"


LONG_MD = f"""# 把 40 分钟访谈拆成能用的知识：一条笔记的完整加工记录

很多人看完长视频会有一种错觉：**我好像都听懂了**。但三天后再问，只剩一个模糊的标题。
问题不在记忆力，而在「记录」和「加工」之间缺了一步。

这篇笔记记录了从下载、转写到出稿的全过程，也保留了每个观点的原片位置，方便你随时回看。

## 一句话总结

长视频不是用来「看完」的，而是用来**切片、提炼、再调用**的：先按语义切成小段，每段给出结论，
再用时间戳把结论钉回原片，最后由知识库接住这些结论。

> {ts('01:12', 72)}

## 为什么长视频笔记总是记不住

### 信息密度和时间长度不匹配

40 分钟的访谈里，真正有信息量的部分可能只有 8 分钟。剩下的时间在铺垫、举例、重复。
如果逐字记录，你得到的是 1.2 万字，而不是 12 个观点。

### 缺少可回看的锚点

纯文字笔记最大的问题是**无法定位**。你记得「他讲过一个关于定价的例子」，但不知道在 17 分钟还是 32 分钟。
时间戳不是装饰，它是笔记和原片之间的索引。

### 记录之后没有下一步

笔记写完就躺在文件夹里，下次写作时想不起来。真正有用的笔记必须能被检索、被引用、被再次加工。

## 四步加工法

{ts('03:12', 192)}

![访谈开场：主持人介绍本期主题](/static/screenshots/note-reading/long-01.svg)

### 第一步：先切片，再总结

按语义把视频切成 5～8 分钟的小段。每段只回答三个问题：

1. 这一段在讨论什么？
2. 结论是什么？
3. 有没有可以直接引用的例子或数字？

切片的好处是**每一段都有独立价值**，即使你只看了其中一段，也能拿走一个完整观点。

### 第二步：标题写成判断句

「关于定价的讨论」是话题，不是结论；「低价获客的前提是复购足够高」才是结论。
标题写成判断句，三个月后你只看目录就能回忆起全文。

{ts('12:40', 760)}

![章节卡片：标题写成判断句，正文控制在 5 行内](/static/screenshots/note-reading/long-02.svg)

### 第三步：把截图和时间戳钉在一起

截图负责「看见」，时间戳负责「回到」。两者缺一不可：

- 只有截图：你知道当时画面上有什么，但不知道前因后果
- 只有时间戳：回看成本高，需要重新拖动进度条
- 两者都有：一眼定位，三秒回看

#### 截图放在哪里

放在**观点结束的位置**，而不是章节开头。读者刚读完一段结论，正好看到对应的画面，
理解成本最低。

### 第四步：让产物继续流动

笔记的终点不是 Markdown 文件，而是知识库。把卡片导出到 Obsidian 后，
它可以被双向链接、被搜索、被下一次写作直接引用。

## 关键步骤对照表

| 阶段 | 主要动作 | 产出 | 常见问题 |
| --- | --- | --- | --- |
| 下载 | 抓音频、封面、字幕 | 本地音频 + 元信息 | 平台风控导致失败 |
| 转写 | 分段转写并保留时间 | 带时间戳的文本 | 专有名词识别错 |
| 总结 | 按章节分层摘要 | 章节卡 + 全文总结 | 模型漏掉后半段 |
| 出稿 | 合并截图与时间戳 | Markdown 笔记 | 图片路径失效 |

## 一个最小可用的提示词

如果你想让模型按这个结构输出，可以直接用下面这段提示词：

```python
prompt = '''
你是视频笔记编辑。请按以下结构输出 Markdown：
1. 一句话总结（不超过 60 字）
2. 3～6 个章节，每节标题写成判断句
3. 每节结尾保留 *Content-[mm:ss] 与 *Screenshot-[mm:ss] 标记
4. 不要编造视频中没有出现的数字和结论
'''
```

注意最后一条：**不要编造**。长视频总结最容易出现的问题，是模型把常识补进了笔记，
读起来很顺，但原片里根本没说过。

## 常见误区

> 笔记不是越全越好。把 40 分钟压成 12 个判断句，比逐字稿更有用。

- **误区一：追求覆盖全部内容**
  实际上，读者只需要能带走的部分。遗漏次要例子不会影响理解。
- **误区二：截图越多越好**
  截图应该服务于观点。一个章节一张，足够。
- **误区三：写完就结束**
  没有进入知识库的笔记，等于没写。

## 下一步

把这份笔记加入知识库，明天写复盘时直接引用；一周后再回看目录，
如果每个标题都能让你想起一个具体判断，这篇笔记就合格了。

{ts('32:18', 1938)}

![收尾：主持人总结四步加工法](/static/screenshots/note-reading/long-03.svg)
"""

NOSHOT_MD = """# 没有截图的笔记，也要能读下去

这是一篇完全没有图片的长文，用来验证纯文字阅读的排版：行宽、行距、标题层级、
列表、引用和表格都不能因为缺少图片而显得松散。

## 阅读节奏

中文长文最舒服的行宽大约在 **30～38 个字**。太宽会让眼睛在换行时丢失位置，
太窄则频繁换行，读起来很累。行距比英文要略大一些，1.8～2.0 比较合适。

段落之间的留白要比行距更明显。如果段间距和行距接近，整页会糊成一片，
读者很难判断哪里是新的一段。

## 标题层级

### 一级标题只出现一次

通常就是笔记标题。它不需要很大，但要和正文有明确的层级差。

#### 更深的层级要克制

四级标题已经很少用了。如果一篇文章出现大量四级标题，说明结构没有收敛，
应该考虑合并章节。

## 列表的两种用法

无序列表适合并列的观点：

- 先切片，再总结
- 标题写成判断句
- 截图和时间戳钉在一起

有序列表适合步骤：

1. 下载音视频
2. 转写文字
3. 总结内容
4. 保存笔记

## 引用

> 好的排版不是让页面变好看，而是让读者忘记排版的存在。

## 表格

| 场景 | 建议行宽 | 建议行距 |
| --- | --- | --- |
| 中文长文 | 30～38 字 | 1.8～2.0 |
| 中英混排 | 60～75 字符 | 1.7～1.9 |
| 代码说明 | 不限制 | 1.6～1.8 |

## 结尾

没有图片时，阅读页依然应该有清晰的节奏和可跳转的目录。这篇笔记到此结束。
"""

MANY_MD = """# 多截图笔记：灯箱、翻页与定位

这条笔记连续放了 6 张截图，用来验证图片画廊的前后翻页、序号、键盘关闭，
以及长文滚动时的懒加载表现。

## 第一组：开场

[原片 @ 00:24](https://www.bilibili.com/video/BV1xx411c7mD?t=24)

![开场画面](/static/screenshots/note-reading/many-01.svg)

[原片 @ 01:36](https://www.bilibili.com/video/BV1xx411c7mD?t=96)

![主题介绍](/static/screenshots/note-reading/many-02.svg)

## 第二组：演示

[原片 @ 03:08](https://www.bilibili.com/video/BV1xx411c7mD?t=188)

![操作演示一](/static/screenshots/note-reading/many-03.svg)

[原片 @ 04:52](https://www.bilibili.com/video/BV1xx411c7mD?t=292)

![操作演示二](/static/screenshots/note-reading/many-04.svg)

## 第三组：收尾

[原片 @ 06:18](https://www.bilibili.com/video/BV1xx411c7mD?t=378)

![结果对比](/static/screenshots/note-reading/many-05.svg)

[原片 @ 07:44](https://www.bilibili.com/video/BV1xx411c7mD?t=464)

![最终效果](/static/screenshots/note-reading/many-06.svg)
"""

BROKEN_MD = f"""# 截图失败时，正文不能被破坏

这篇笔记故意包含一张 404 的图片，以及一个没有替换成功的截图标记，
用来验证降级：出现占位而不是破图，正文和时间戳依然可读。

## 正常段落

{ts('02:20', 140)}

下面这张图的地址是失效的：

![应该出现但加载失败的截图](/static/screenshots/note-reading/missing.svg)

## 截图生成失败

有些情况下后端截图全部失败，会保留原始标记。前端应该把它显示成一个占位卡片：

*Screenshot-[05:10]*

## 结束

即使图片全部不可用，目录、排版和时间戳跳转都应该正常工作。
"""


def document(doc_id, title, content, **overrides):
    data = {
        "id": doc_id,
        "task_id": f"task-{doc_id}",
        "title": title,
        "platform": "bilibili",
        "media_type": "video",
        "content": content,
        "summary": content.split("\n")[0].lstrip("# ").strip(),
        "duration": 2438,
        "created_at": iso(3600),
        "favorite": doc_id == "doc-long",
        "model_name": "deepseek-chat",
        "provider_id": "provider-1",
        "note_style_type": "general",
        "note_depth": "deep",
        "video_url": VIDEO,
        "segments": [
            {"start": 0, "end": 12, "text": "今天想聊聊长视频笔记为什么记不住。"},
            {"start": 12, "end": 34, "text": "问题通常不在记录，而在没有加工。"},
            {"start": 192, "end": 228, "text": "第一步是先切片，再总结。"},
        ],
        "tags": ["知识管理", "笔记"],
    }
    data.update(overrides)
    return data


DOCUMENTS = [
    document("doc-long", "把 40 分钟访谈拆成能用的知识：一条笔记的完整加工记录", LONG_MD),
    document("doc-noshot", "没有截图的笔记，也要能读下去", NOSHOT_MD, note_style_type="article", note_depth="standard"),
    document("doc-many", "多截图笔记：灯箱、翻页与定位", MANY_MD, note_style_type="tutorial", note_depth="deep"),
    document("doc-broken", "截图失败时，正文不能被破坏", BROKEN_MD, note_style_type="general", note_depth="brief"),
]

PALETTES = [
    ("#2563eb", "#0f172a"),
    ("#0d9488", "#082f2b"),
    ("#7c3aed", "#1e1b4b"),
    ("#db2777", "#3b0764"),
    ("#ea580c", "#431407"),
    ("#0891b2", "#083344"),
]


def screenshot_svg(name):
    digest = int(hashlib.sha1(name.encode("utf-8")).hexdigest(), 16)
    top, bottom = PALETTES[digest % len(PALETTES)]
    number = (digest % 6) + 1
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="1600" height="900" viewBox="0 0 1600 900">
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="{top}"/>
      <stop offset="100%" stop-color="{bottom}"/>
    </linearGradient>
    <radialGradient id="glow" cx="0.5" cy="0.5" r="0.5">
      <stop offset="0%" stop-color="#ffffff" stop-opacity="0.22"/>
      <stop offset="100%" stop-color="#ffffff" stop-opacity="0"/>
    </radialGradient>
  </defs>
  <rect width="1600" height="900" fill="url(#bg)"/>
  <circle cx="800" cy="420" r="360" fill="url(#glow)"/>
  <rect x="80" y="70" width="1440" height="760" rx="18" fill="#000000" opacity="0.28"/>
  <circle cx="800" cy="400" r="86" fill="#ffffff" opacity="0.14"/>
  <path d="M775 358 L850 400 L775 442 Z" fill="#ffffff" opacity="0.9"/>
  <text x="800" y="590" text-anchor="middle" font-family="'PingFang SC','Microsoft YaHei',sans-serif" font-size="42" fill="#ffffff" opacity="0.92">演示截图 {number:02d}</text>
  <text x="800" y="640" text-anchor="middle" font-family="'PingFang SC','Microsoft YaHei',sans-serif" font-size="24" fill="#ffffff" opacity="0.6">BiliNote 笔记阅读 P1 验证素材</text>
  <rect x="80" y="742" width="1440" height="88" fill="#000000" opacity="0.45"/>
  <text x="120" y="798" font-family="'PingFang SC','Microsoft YaHei',sans-serif" font-size="30" fill="#ffffff" opacity="0.9">长视频不是用来看完的，而是用来切片、提炼、再调用。</text>
</svg>"""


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

    def do_OPTIONS(self):
        self._send(204, raw=b"")

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)

        if path.startswith("/static/"):
            name = path.split("/")[-1]
            if "missing" in name:
                return self._send(404, {"detail": "image not found"})
            return self._send(200, raw=screenshot_svg(name).encode("utf-8"), content_type="image/svg+xml")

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
            ])
        if path == "/api/system_capabilities":
            return self._ok({
                "device": {"device": "cpu", "reason": "未检测到可用 NVIDIA 显卡，本次使用 CPU 转写"},
                "capabilities": {
                    "ok": False, "reason": "未检测到可用 NVIDIA 显卡", "reason_code": "no_cuda_device",
                    "gpu_name": None, "vram_mb": None, "missing": [], "checked_paths": [],
                },
            })
        if path == "/api/transcriber_config":
            return self._ok({"transcriber_type": "fast-whisper", "whisper_model": "small", "device": "cpu"})
        if path == "/api/tasks/batch_status":
            return self._ok([])
        if path == "/api/tasks":
            return self._ok(self._page([], query, default_size=50))
        if path.startswith("/api/tasks/"):
            return self._send(404, {"detail": "Task not found"})
        if path == "/api/documents":
            items = list(DOCUMENTS)
            keyword = (query.get("keyword", [""])[0] or "").lower()
            if keyword:
                items = [d for d in items if keyword in d["title"].lower()]
            return self._ok(self._page(items, query))
        if path.startswith("/api/documents/"):
            doc_id = path.split("/")[3]
            for doc in DOCUMENTS:
                if doc["id"] == doc_id:
                    return self._ok(doc)
            return self._send(404, {"detail": "Document not found"})
        if path == "/api/knowledge/config":
            return self._ok({
                "enabled": True, "vault_path": "/tmp/obsidian-vault", "target_folder": "BiliNote/Inbox",
                "auto_export": True, "webhook_enabled": False, "webhook_url": "",
                "daily_brief_time": "21:30", "weekly_review_day": 6, "weekly_review_time": "20:00",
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
            return self._ok({"status": "SUCCESS", "task_id": path.split("/")[-1]})
        return self._send(404, {"detail": "Not Found"})

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path
        length = int(self.headers.get("Content-Length") or 0)
        if length:
            self.rfile.read(length)

        if path.startswith("/api/knowledge/export/"):
            document_id = path.rstrip("/").split("/")[-1]
            return self._ok({
                "id": "export-1",
                "document_id": document_id,
                "file_path": f"/tmp/obsidian-vault/BiliNote/Inbox/{document_id}.md",
                "status": "success",
                "exported_at": iso(0),
            }, msg="已导出到 Obsidian")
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
        if parsed.path.startswith("/api/documents/"):
            return self._ok({"deleted": True})
        return self._send(404, {"detail": "Not Found"})


if __name__ == "__main__":
    server = ThreadingHTTPServer(("127.0.0.1", 8483), Handler)
    print("note-reading mock backend listening on 8483", flush=True)
    server.serve_forever()
