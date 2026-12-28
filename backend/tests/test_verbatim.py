"""书面原文（verbatim）第二份产出的离线测试。

覆盖用户拍板的硬要求：默认双产物、保留率 / 8-gram、第三人称与整段删除拒绝、
原文失败不阻断任务、单独重试、Obsidian 双文件互链、密度脚本判定。
"""

from __future__ import annotations

import json

import pytest
import yaml
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.engine import Base
from app.models.audio_model import AudioDownloadResult
from app.services import note as note_service

# 全量 pytest 里有个别用例会替换 sys.modules["app.models.*"]，这里从已加载的
# note 模块取真实类型，避免收集顺序导致 ImportError。
TranscriptResult = note_service.TranscriptResult
TranscriptSegment = note_service.TranscriptSegment
from app.services.knowledge_config_manager import KnowledgeConfigManager
from app.services.knowledge_export import ObsidianExporter, register_document_from_note, slugify
from app.services.long_video.assembler import assemble_note
from app.services.long_video.types import ChapterCard, ChapterOutline, ComposeResult, OutlinePlan
from app.services.note_density import (
    check_note_density,
    extract_quotes,
    min_chars_per_minute,
    parse_sections,
)
from app.services.verbatim import VerbatimGenerator, VerbatimResult
from app.services.verbatim.generator import VERBATIM_INLINE_MARKDOWN_MAX
from app.services.verbatim.quality import (
    analyze_speaker_labels,
    eight_gram_overlap,
    retention_ratio,
)
from app.services.verbatim.retry import VerbatimRetryError, retry_verbatim
from app.utils.note_helper import replace_content_markers

SENTENCES = [
    "我们先用 Docker 部署 FastAPI 项目，需要确认 Docker 版本在 24 以上，否则 Compose 写法会不一样。",
    "Dockerfile 只有三步，关键是依赖缓存的顺序，先复制依赖清单再安装，最后复制其余代码。",
    "如果顺序反了，每次改代码都会重新安装依赖，构建会非常慢，这一点我在实际项目里踩过坑。",
    "运行容器前要检查端口映射和环境变量，确认数据库地址与密钥都通过环境变量注入，不要写死。",
    "最后还要检查日志和健康检查接口，确认容器启动后能正常返回，否则要回滚到上一个镜像版本。",
]


def make_transcript(sentences=None, step=20.0) -> TranscriptResult:
    items = sentences or SENTENCES
    segments = [
        TranscriptSegment(start=index * step, end=index * step + step - 1, text=text)
        for index, text in enumerate(items)
    ]
    return TranscriptResult(language="zh", full_text="\n".join(items), segments=segments)


def make_audio(duration=120.0) -> AudioDownloadResult:
    return AudioDownloadResult(
        file_path="",
        title="Docker 部署 FastAPI",
        duration=duration,
        cover_url=None,
        platform="bilibili",
        video_id="v1",
        raw_info={},
        media_type="video",
    )


class FakeLLM:
    """给 VerbatimGenerator 的最小补全实现，按顺序返回预置 JSON。"""

    def __init__(self, payloads, *, model="fake-model"):
        self.payloads = list(payloads)
        self.calls = 0
        self.model_name = model

    def complete(self, messages, temperature=None):
        self.calls += 1
        payload = self.payloads[min(self.calls - 1, len(self.payloads) - 1)]
        if isinstance(payload, Exception):
            raise payload
        if isinstance(payload, str):
            return payload
        return json.dumps(payload, ensure_ascii=False)


def block_payload(paragraphs, heading="环境与镜像构建", dropped=None):
    return {
        "heading": heading,
        "paragraphs": [
            {"ts": f"{index * 20 // 60:02d}:{index * 20 % 60:02d}", "text": text}
            for index, text in enumerate(paragraphs)
        ],
        "dropped": dropped or [],
        "uncertain": [],
    }


def test_generator_keeps_information_and_meets_hard_metrics():
    transcript = make_transcript()
    payload = block_payload(SENTENCES)
    llm = FakeLLM([payload])

    result = VerbatimGenerator(llm=llm, transcript=transcript, duration=120).run()

    assert result.status == "ok"
    assert result.ratio >= 0.78
    assert result.qa["eight_gram"] >= 0.70
    assert result.qa["retention"] >= 0.78
    assert result.degraded_blocks == []
    assert "*Content-[00:00]*" in result.markdown
    assert SENTENCES[0] in result.markdown


def test_generator_qa_reports_speaker_labels_without_penalizing_metrics():
    transcript = make_transcript()
    labeled = [
        f"{['[主持人]', '[嘉宾]', '【主持人】', '[说话人1]', '[嘉宾]'][index]} {text}"
        for index, text in enumerate(SENTENCES)
    ]
    llm = FakeLLM([block_payload(labeled)])

    result = VerbatimGenerator(llm=llm, transcript=transcript, duration=120).run()

    assert result.status == "ok"
    assert result.qa["speaker_labels"] == len(SENTENCES)
    assert result.qa["speaker_label_ratio"] == 1.0
    assert result.qa["retention"] >= 0.78
    assert result.qa["eight_gram"] >= 0.70
    assert "[主持人] " in result.markdown


def test_low_retention_output_is_rejected_without_retry_and_degraded_to_faithful_cleanup():
    transcript = make_transcript()
    summary_like = block_payload(["我们做了测试，效果不错。"])
    llm = FakeLLM([summary_like])

    result = VerbatimGenerator(llm=llm, transcript=transcript, duration=120).run()

    # 单次尝试失败即降级为确定性轻清洗：不为格式重试烧 token，信息也不能丢
    assert llm.calls == 1
    assert result.status == "partial"
    assert result.degraded_blocks == [0]
    assert result.ratio >= 0.78
    assert any("保留率" in warning for warning in result.qa["warnings"])
    assert "Dockerfile 只有三步" in result.markdown


def test_third_person_rewrite_is_rejected():
    source = [
        "我觉得这个方案可行，因为我们的测试数据表明延迟下降了百分之三十，这个结论我比较确定。",
        "我们下周会把这个方案推广到另外两个业务线，先观察一周的稳定性，再决定是否继续扩容。",
        "我个人更担心的是运维成本，如果监控跟不上，出了问题很难快速定位，这一点必须提前准备。",
        "最后我想提醒大家，上线前一定要做压测，不要只看平均值，尾延迟才是最容易被忽略的指标。",
    ]
    transcript = make_transcript(source)
    rewritten = block_payload(
        [
            "他表示这个方案可行，因为测试数据表明延迟下降了百分之三十。",
            "该团队下周会把这个方案推广到另外两个业务线，先观察一周的稳定性。",
            "作者更担心的是运维成本，如果监控跟不上，出了问题很难快速定位。",
            "视频中提到上线前一定要做压测，不要只看平均值，尾延迟才是最容易被忽略的指标。",
        ]
    )
    llm = FakeLLM([rewritten, rewritten])

    result = VerbatimGenerator(llm=llm, transcript=transcript, duration=120).run()

    assert result.status == "partial"
    assert result.degraded_blocks == [0]
    assert any("第三人称" in warning for warning in result.qa["warnings"])
    assert "我觉得这个方案可行" in result.markdown


def test_deleting_a_whole_segment_is_rejected():
    transcript = make_transcript()
    partial = block_payload([SENTENCES[0], SENTENCES[1], SENTENCES[2]])
    llm = FakeLLM([partial, partial])

    result = VerbatimGenerator(llm=llm, transcript=transcript, duration=120).run()

    assert result.status == "partial"
    assert result.degraded_blocks == [0]
    assert any("整段删除" in warning for warning in result.qa["warnings"])
    assert SENTENCES[3] in result.markdown


class FakeDownloader:
    media_type = "video"

    def download_subtitles(self, *args, **kwargs):
        return None

    def download(self, *args, **kwargs):
        return make_audio()


class SummaryGPT:
    model = "fake-model"

    def __init__(self, verbatim_payload, *, fail_verbatim=False):
        self.verbatim_payload = verbatim_payload
        self.fail_verbatim = fail_verbatim
        self.summarize_calls = 0
        self.complete_calls = 0

    def summarize(self, source, on_chunk=None):
        self.summarize_calls += 1
        return "## 一句话结论\n\nDocker 部署要先确认版本与依赖缓存顺序。"

    def complete_text(self, messages, **kwargs):
        self.complete_calls += 1
        if self.fail_verbatim:
            raise RuntimeError("verbatim backend down")
        return json.dumps(self.verbatim_payload, ensure_ascii=False)


def _make_generator(monkeypatch, note_dir: Path, transcript, gpt):
    generator = note_service.NoteGenerator.__new__(note_service.NoteGenerator)
    generator.model_size = "tiny"
    generator.device = None
    generator.transcriber_type = "fast-whisper"
    generator.transcriber = None
    generator.video_path = None
    generator.video_img_urls = []
    generator._run_token = None
    generator._task_id = None
    generator._long_video_degradation = None
    generator._long_video_chapters = []
    generator._density_result = None
    generator._get_downloader = lambda platform: FakeDownloader()
    generator._get_gpt = lambda model_name, provider_id: gpt
    generator._get_transcript = lambda **kwargs: transcript
    generator._save_metadata = lambda **kwargs: None
    generator._update_status = lambda *args, **kwargs: None
    generator._emit_event = lambda *args, **kwargs: None
    monkeypatch.setattr(note_service, "NOTE_OUTPUT_DIR", note_dir)
    monkeypatch.setenv("NOTE_OUTPUT_DIR", str(note_dir))
    return generator


def test_to_dict_omits_markdown_over_inline_limit():
    """spec 2.6：超过 200,000 字符只写 file，markdown 置 null。"""
    big = "字" * (VERBATIM_INLINE_MARKDOWN_MAX + 1)
    payload = VerbatimResult(
        markdown=big,
        status="ok",
        source_chars=len(big),
        output_chars=len(big),
        ratio=0.9,
        blocks=1,
        chapters=1,
        degraded_blocks=[],
        dropped={},
        model="fake-model",
        prompt_version="verbatim-v1",
        duration_ms=1,
        qa={},
    ).to_dict(file_path="note_results/big.verbatim.md")

    assert payload["markdown"] is None
    assert payload["markdown_omitted"] is True
    assert payload["file"] == "note_results/big.verbatim.md"

    small = "字" * VERBATIM_INLINE_MARKDOWN_MAX
    kept = VerbatimResult(
        markdown=small,
        status="ok",
        source_chars=len(small),
        output_chars=len(small),
        ratio=0.9,
        blocks=1,
        chapters=1,
        degraded_blocks=[],
        dropped={},
        model="fake-model",
        prompt_version="verbatim-v1",
        duration_ms=1,
        qa={},
    ).to_dict(file_path="note_results/small.verbatim.md")

    assert kept["markdown"] == small
    assert kept["markdown_omitted"] is False


def test_note_generation_writes_two_products(monkeypatch, tmp_path):
    note_dir = tmp_path / "note_results"
    note_dir.mkdir(exist_ok=True)
    transcript = make_transcript()
    gpt = SummaryGPT(block_payload(SENTENCES))
    generator = _make_generator(monkeypatch, note_dir, transcript, gpt)

    result = generator.generate(
        video_url="https://www.bilibili.com/video/BV1xx411c7mD",
        platform="bilibili",
        task_id="task-two-products",
        model_name="fake-model",
        provider_id="p1",
    )

    assert result is not None
    assert result.verbatim["status"] == "ok"
    assert result.verbatim["markdown"]
    verbatim_file = note_dir / "task-two-products.verbatim.md"
    assert verbatim_file.exists()
    assert verbatim_file.read_text(encoding="utf-8") == result.verbatim["markdown"]

    payload = json.loads((note_dir / "task-two-products.json").read_text(encoding="utf-8"))
    assert "## 一句话结论" in payload["markdown"]
    assert payload["verbatim"]["status"] == "ok"
    assert payload["verbatim"]["ratio"] >= 0.78
    assert payload["verbatim"]["qa"]["eight_gram"] >= 0.70


def test_verbatim_failure_does_not_fail_the_note(monkeypatch, tmp_path):
    note_dir = tmp_path / "note_results"
    note_dir.mkdir(exist_ok=True)
    transcript = make_transcript()

    class BrokenGenerator:
        def __init__(self, **kwargs):
            raise RuntimeError("verbatim unavailable")

    monkeypatch.setattr(note_service, "VerbatimGenerator", BrokenGenerator)
    gpt = SummaryGPT(block_payload(SENTENCES))
    generator = _make_generator(monkeypatch, note_dir, transcript, gpt)

    result = generator.generate(
        video_url="https://www.bilibili.com/video/BV1xx411c7mD",
        platform="bilibili",
        task_id="task-verbatim-failed",
        model_name="fake-model",
        provider_id="p1",
    )

    assert result is not None
    assert "## 一句话结论" in result.markdown
    assert result.verbatim["status"] == "failed"
    assert result.verbatim["retryable"] is True
    payload = json.loads((note_dir / "task-verbatim-failed.json").read_text(encoding="utf-8"))
    assert payload["verbatim"]["status"] == "failed"


def test_read_verbatim_meta_for_detail_page(tmp_path):
    """笔记库详情页要靠结果 JSON 补 warnings / 保留率 / 原文文件路径。"""
    from app.services.verbatim.store import read_verbatim_meta

    note_dir = tmp_path / "note_results"
    (note_dir / "meta-task.json").write_text(
        json.dumps(
            {
                "markdown": "## 总结",
                "verbatim": {
                    "status": "partial",
                    "markdown": None,
                    "markdown_omitted": True,
                    "file": "note_results/meta-task.verbatim.md",
                    "ratio": 0.82,
                    "degraded_blocks": [1],
                    "qa": {"warnings": ["第 2 块：保留率偏低", 12]},
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    meta = read_verbatim_meta("meta-task", root=note_dir)

    assert meta["verbatim_warnings"] == ["第 2 块：保留率偏低", "12"]
    assert meta["verbatim_ratio"] == 0.82
    assert meta["verbatim_degraded_blocks"] == [1]
    assert meta["verbatim_file_path"].endswith("meta-task.verbatim.md")
    assert read_verbatim_meta("missing-task", root=note_dir) == {}


def test_retry_verbatim_only_reruns_verbatim(tmp_path):
    note_dir = tmp_path / "note_results"
    note_dir.mkdir(exist_ok=True)
    transcript = make_transcript()
    result_payload = {
        "markdown": "## 一句话结论\n\nDocker 部署要先确认版本。",
        "transcript": {
            "language": "zh",
            "full_text": transcript.full_text,
            "segments": [
                {"start": seg.start, "end": seg.end, "text": seg.text}
                for seg in transcript.segments
            ],
        },
        "audio_meta": {
            "file_path": "",
            "title": "Docker 部署 FastAPI",
            "duration": 120,
            "cover_url": None,
            "platform": "bilibili",
            "video_id": "v1",
            "raw_info": {},
            "media_type": "video",
        },
        "verbatim": {"status": "failed", "markdown": None, "retryable": True},
    }
    (note_dir / "retry-task.json").write_text(
        json.dumps(result_payload, ensure_ascii=False), encoding="utf-8"
    )

    llm = FakeLLM([block_payload(SENTENCES)])
    payload = retry_verbatim("retry-task", adapter=llm, note_dir=note_dir)

    assert payload["status"] == "ok"
    assert payload["model"] == "fake-model"
    assert llm.calls >= 1
    updated = json.loads((note_dir / "retry-task.json").read_text(encoding="utf-8"))
    assert updated["verbatim"]["status"] == "ok"
    assert (note_dir / "retry-task.verbatim.md").exists()
    # 总结没有重跑
    assert updated["markdown"] == result_payload["markdown"]


def test_retry_verbatim_requires_transcript(tmp_path):
    note_dir = tmp_path / "note_results"
    note_dir.mkdir(exist_ok=True)
    (note_dir / "no-transcript.json").write_text(
        json.dumps({"markdown": "## 总结\n\n内容"}, ensure_ascii=False), encoding="utf-8"
    )
    with pytest.raises(VerbatimRetryError):
        retry_verbatim("no-transcript", adapter=FakeLLM([block_payload(SENTENCES)]), note_dir=note_dir)


MARKDOWN = """## 一句话结论

Docker 部署先确认版本与依赖缓存顺序。

## 术语与数字

暂无

## 章节详解

Dockerfile 只有三步，关键是先复制依赖清单再安装，最后复制其余代码，这样能利用缓存。

Dockerfile 只有三步，关键是先复制依赖清单再安装，最后复制其余代码，这样能利用缓存。

> 「这句话在转写里根本不存在，只是一句编造的引用。」 *Content-[00:10]*

占位符 {term} 还没有替换。
"""


def test_density_check_flags_empty_shell_repeat_placeholder_and_fake_quote():
    result = check_note_density(
        MARKDOWN,
        transcript_text="Dockerfile 只有三步，关键是先复制依赖清单再安装，最后复制其余代码。",
        duration_seconds=180,
        require_quotes=True,
    )

    codes = {item["code"] for item in result["violations"]}
    assert result["passed"] is False
    assert "empty_shell" in codes
    assert "repeated_span" in codes
    assert "placeholder" in codes
    assert "quote_not_locatable" in codes
    assert result["checks"]["empty_shell_sections"] == ["术语与数字"]
    assert result["checks"]["repeated_spans"]


def test_density_check_passes_clean_note():
    markdown = """## 一句话结论

Docker 部署先确认版本与依赖缓存顺序。

## 章节详解

Dockerfile 只有三步，先复制依赖清单再安装，最后复制其余代码。

> 「先复制依赖清单再安装」

## 行动建议

先在本地跑通构建，再上服务器。
"""
    result = check_note_density(
        markdown,
        transcript_text="Dockerfile 只有三步，先复制依赖清单再安装，最后复制其余代码。",
        duration_seconds=180,
        min_cpm=1,
        max_cpm=1000,
    )
    assert result["passed"] is True


def _dense_bodies() -> dict[int, str]:
    return {
        1: (
            "缓存分层的关键是让依赖安装与代码复制停留在不同镜像层。团队先复制依赖清单并安装依赖，"
            "再复制其余源码，这样修改业务代码不会让依赖层失效。构建日志里可以观察每层是命中缓存"
            "还是重新执行，从而验证策略确实生效。固定基础镜像版本与依赖锁定文件，可以避免上游标签"
            "漂移导致缓存键变化。跨平台构建时缓存键还要包含架构与操作系统，防止错误产物被复用。"
            "构建目录与包管理器缓存需要显式挂载，否则容器退出后缓存随之丢失。"
        ),
        2: (
            "构建收益要分阶段测量，不能只看总时长。先在干净环境记录基线，再启用依赖层缓存重复同一"
            "提交。观察拉取镜像、安装依赖、复制代码与运行测试四段耗时，确认收益来自缓存而不是网络"
            "波动。缓存命中时依赖安装会从数分钟降到数秒，代码复制与测试时间基本不变。把数据记录到"
            "构建报表并连续观察一周，才能区分偶发波动和稳定改进。若收益不明显，检查缓存挂载路径与"
            "权限，确认写入的缓存下一轮能读到。"
        ),
        3: (
            "流程改造从目录结构和提交习惯开始。把依赖清单放在仓库根部，源码放入独立目录，确保复制"
            "顺序稳定。流水线先恢复缓存，再安装依赖，最后复制源码并执行构建。镜像构建与流水线缓存"
            "使用同一套键规则，避免本地和线上行为不一致。发布阶段复用构建产物，回滚时直接使用上一次"
            "镜像。团队约定依赖升级窗口，集中处理版本变更，避免每天触发全量缓存失效。监控面板展示"
            "命中率、构建时长与失败率，异常时提醒负责人。"
        ),
    }


def test_density_check_passes_real_long_form_output():
    plan = OutlinePlan(
        chapters=[
            ChapterOutline(index=1, title="依赖分层", start=0, end=120),
            ChapterOutline(index=2, title="构建收益", start=120, end=240),
            ChapterOutline(index=3, title="流程改造", start=240, end=360),
        ],
        duration=360,
    )
    quotes = [
        {"ts": "00:10", "text": "先复制依赖清单再安装依赖"},
        {"ts": "02:10", "text": "缓存命中时依赖安装会降到数秒"},
        {"ts": "04:10", "text": "流水线先恢复缓存再安装依赖"},
    ]
    cards = [
        ChapterCard(
            index=index,
            title=chapter.title,
            start=chapter.start,
            end=chapter.end,
            points=[f"{chapter.title}需要按证据链展开，不堆砌并列口号。"],
            conclusion=f"{chapter.title}的结论要落回构建流程。",
            quotes=[quotes[index - 1]],
        )
        for index, chapter in enumerate(plan.chapters, start=1)
    ]
    markdown, _ = assemble_note(
        "缓存优化实战",
        plan,
        cards,
        [],
        ComposeResult(
            one_line_conclusion="构建慢的根因是依赖层缓存没有命中。",
            highlights=["依赖顺序决定缓存命中", "缓存收益落在构建时长"],
            actions=["把依赖清单单独复制到镜像里"],
        ),
        bodies=_dense_bodies(),
        include_content_markers=True,
    )

    assert "## 正文" in markdown
    assert "### 1." in markdown
    result = check_note_density(
        markdown,
        transcript_text="。".join(item["text"] for item in quotes),
        duration_seconds=360,
        note_depth="standard",
    )

    assert result["passed"] is True, result["violations"]
    assert result["thresholds"]["min_chars_per_minute"] == 90
    chapters = result["checks"]["chapters"]
    assert [item["heading"].split()[0] for item in chapters] == ["1.", "2.", "3."]
    assert all(item["chars_per_minute"] >= 90 for item in chapters)
    assert all(item["topics"] <= 2 for item in chapters)


def test_density_hour_timestamp_and_threshold_config(monkeypatch):
    monkeypatch.delenv("DENSITY_MIN_CHARS_PER_MINUTE", raising=False)
    for depth in ("BRIEF", "STANDARD", "DEEP"):
        monkeypatch.delenv(f"DENSITY_MIN_CHARS_PER_MINUTE_{depth}", raising=False)
    monkeypatch.delenv("DENSITY_MAX_TOPICS_PER_CHAPTER", raising=False)

    assert min_chars_per_minute("brief") == 60
    assert min_chars_per_minute("standard") == 90
    assert min_chars_per_minute("deep") == 120
    monkeypatch.setenv("DENSITY_MIN_CHARS_PER_MINUTE_DEEP", "150")
    assert min_chars_per_minute("deep") == 150

    body = (
        "小时级时间码要按实际秒数换算，不能把一小时节目压成半分钟。"
        "章节字数密度需要和评分卡三档对齐，评审才能直接引用实测值。"
        "构建缓存按依赖层拆分后，日常提交只重建源码层，安装步骤直接命中。"
        "固定基础镜像与依赖锁定文件，可以避免上游标签漂移改变缓存键。"
        "跨平台构建时缓存键还要包含架构与操作系统，防止错误产物被复用。"
        "把命中率、构建时长与失败率写进报表，连续观察一周再判断收益。"
        "若收益不明显，先检查缓存挂载路径与权限，确认写入的缓存下一轮能读到。"
        "团队约定依赖升级窗口，集中处理版本变更，避免每天触发全量缓存失效。"
    )
    markdown = (
        "## 正文\n\n"
        "### 1. 一小时后的章节 [1:02:30–1:05:00] *Content-[1:02:30]*\n\n"
        f"{body}\n"
    )
    sections = parse_sections(markdown)
    assert sections[0]["timestamps"] == [3750]

    result = check_note_density(
        markdown,
        duration_seconds=3900,
        note_depth="standard",
    )
    chapter = result["checks"]["chapters"][0]
    assert chapter["minutes"] == 2.5
    assert chapter["chars_per_minute"] > 90
    assert result["thresholds"]["min_chars_per_minute"] == 90
    assert result["passed"] is True

    low = check_note_density(
        "## 正文\n\n### 1. 一小时后的章节 [1:02:30–1:05:00] *Content-[1:02:30]*\n\n短内容。",
        duration_seconds=3900,
        note_depth="standard",
    )
    assert low["passed"] is False
    assert any("[密度校验]" in warning for warning in low["warnings"])
    assert low["checks"]["chapters"][0]["chars_per_minute"] < 90

    replaced = replace_content_markers(
        "*Content-[1:02:30]*", "BV1xx411c7mD", "bilibili"
    )
    assert "t=3750" in replaced
    assert "1:02:30" in replaced


def test_parse_sections_keeps_short_h2_as_chapters():
    sections = parse_sections(
        "## 开头\n\n先把依赖清单复制进镜像。\n\n"
        "## 核心\n\n再复制源码并执行构建。\n\n"
        "## 一句话结论\n\n缓存顺序决定构建时长。"
    )
    assert [(item["heading"], item["chapter"]) for item in sections] == [
        ("开头", True),
        ("核心", True),
        ("一句话结论", False),
    ]


def test_density_chapter_minutes_prefers_heading_range_over_sparse_markers():
    body = (
        "这一章讨论缓存键的组成与依赖版本的关系，正文里的 Content 标记比较稀疏，"
        "不能拿第一个标记当章节起点。\n\n*Content-[07:30]*\n\n"
        "后半段继续解释跨平台构建时缓存键要包含架构与操作系统，避免错误产物被复用。"
    )
    markdown = (
        "## 正文\n\n"
        "### 5. 缓存键边界 [05:00–08:26]\n\n"
        f"{body}\n\n"
        "### 6. 构建收益 [08:26–11:00]\n\n"
        "下一章从八分二十六秒开始，正文标记同样只是稀疏提示。\n\n*Content-[09:45]*\n"
    )
    result = check_note_density(
        markdown,
        duration_seconds=660,
        min_cpm=1,
        max_cpm=1000,
        require_quotes=False,
    )
    chapters = result["checks"]["chapters"]
    assert chapters[0]["minutes"] == 3.43
    assert chapters[0]["chars_per_minute"] < 120
    assert chapters[1]["minutes"] == 2.57
    assert result["checks"]["timeline"] == {
        "total_minutes": 11.0,
        "chapters_minutes": 6.0,
        "delta_minutes": -5.0,
    }


def test_density_flags_chapter_duration_outlier_and_timeline_mismatch():
    markdown = """## 正文

### 1. 短章 [00:00–01:00] *Content-[00:00]*

短章正文只占一分钟。

### 2. 异常长章 [01:00–26:00] *Content-[01:00]*

长章正文明显超出整篇总时长，说明时间码或边界解析有问题。
"""
    result = check_note_density(
        markdown,
        duration_seconds=1200,
        min_cpm=0,
        max_cpm=10000,
        require_quotes=False,
    )
    codes = {item["code"] for item in result["violations"]}
    assert "chapter_duration_outlier" in codes
    assert "chapter_timeline_mismatch" in codes
    assert result["checks"]["timeline"]["chapters_minutes"] == 26.0
    assert result["checks"]["timeline"]["delta_minutes"] == 6.0


def test_density_89_9_cpm_is_not_rounded_up_to_threshold():
    markdown = "## 正文\n\n### 1. 密度临界章 [00:00–10:00]\n\n" + ("字" * 899)
    result = check_note_density(
        markdown,
        duration_seconds=600,
        note_depth="standard",
        require_quotes=False,
    )
    chapter = result["checks"]["chapters"][0]
    assert chapter["chars_per_minute"] == 89.9
    assert chapter["ok"] is False
    assert result["passed"] is False


def test_speaker_labels_do_not_change_verbatim_metrics():
    plain = (
        "我们先用 Docker 部署 FastAPI 项目，需要确认 Docker 版本在 24 以上。\n"
        "Dockerfile 只有三步，关键是依赖缓存的顺序，先复制依赖清单再安装。\n"
        "如果顺序反了，每次改代码都会重新安装依赖，构建会非常慢。\n"
        "运行容器前要检查端口映射和环境变量，确认数据库地址通过环境变量注入。"
    )
    labeled = (
        "[主持人] 我们先用 Docker 部署 FastAPI 项目，需要确认 Docker 版本在 24 以上。\n"
        "[嘉宾] Dockerfile 只有三步，关键是依赖缓存的顺序，先复制依赖清单再安装。\n"
        "【主持人】如果顺序反了，每次改代码都会重新安装依赖，构建会非常慢。\n"
        "[说话人1] 运行容器前要检查端口映射和环境变量，确认数据库地址通过环境变量注入。"
    )

    clean, label_count, coverage = analyze_speaker_labels(labeled)
    assert clean == plain
    assert label_count == 4
    assert coverage == 1.0
    assert abs(retention_ratio(plain, labeled) - retention_ratio(plain, plain)) <= 0.005
    assert abs(eight_gram_overlap(plain, labeled) - eight_gram_overlap(plain, plain)) <= 0.005


def test_extract_quotes_only_keeps_direct_quote_blocks():
    markdown = """## 正文

> **编者注（00:00–01:00）**：开场寒暄与赞助口播，与主题无关。

### 1. 第一章 [00:00–05:00] *Content-[00:00]*

正文继续。

> 这是一段普通引用，既没有时间码也不在章末。

正文继续。

> **提示**：以上是概括，不是原话。

> "带时间码的直引内容" *Content-[00:10]*

> 「章末无标记直引内容」

### 2. 第二章 [05:00–10:00] *Content-[05:00]*

第二章正文。
"""
    assert extract_quotes(markdown) == ["带时间码的直引内容", "章末无标记直引内容"]


def test_density_warns_when_chapter_has_more_than_two_topics():
    markdown = """## 正文

### 1. 五个论点挤在一章 [00:00–05:00] *Content-[00:00]*

**本章论点**

- 第一个并列主题说明缓存分层。
- 第二个并列主题说明镜像版本。
- 第三个并列主题说明依赖锁定。
- 第四个并列主题说明跨平台构建。
- 第五个并列主题说明缓存清理。
"""
    result = check_note_density(
        markdown,
        duration_seconds=300,
        min_cpm=1,
        max_cpm=1000,
    )
    codes = [item["code"] for item in result["violations"]]
    assert "too_many_topics" in codes
    assert result["checks"]["chapters"][0]["topics"] == 5
    assert result["checks"]["chapters"][0]["min_chars_per_minute"] == 1
    assert result["passed"] is False


@pytest.fixture()
def db(tmp_path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, autocommit=False, autoflush=False)()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def test_obsidian_export_writes_two_linked_files(tmp_path, db):
    vault = tmp_path / "vault"
    vault.mkdir()
    note_dir = tmp_path / "note_results"
    note_dir.mkdir(exist_ok=True)

    note = {
        "markdown": MARKDOWN.replace("暂无", "Docker 版本、缓存、端口映射"),
        "transcript": {
            "language": "zh",
            "full_text": "Dockerfile 只有三步，先复制依赖清单再安装。",
            "segments": [
                {"start": 0, "end": 5, "text": "Dockerfile 只有三步，先复制依赖清单再安装。"}
            ],
        },
        "audio_meta": {
            "file_path": "",
            "title": "Docker 部署 FastAPI",
            "duration": 300,
            "cover_url": "",
            "platform": "bilibili",
            "video_id": "v1",
            "raw_info": {"webpage_url": "https://www.bilibili.com/video/BV1xx411c7mD"},
            "media_type": "video",
        },
        "verbatim": {
            "schema": "pageboy.verbatim/v1",
            "status": "ok",
            "markdown": "## 环境与镜像构建\n\n我们先用 Docker 部署 FastAPI 项目，需要确认版本。",
            "ratio": 0.86,
        },
    }
    task_id = "task-export-verbatim"
    (note_dir / f"{task_id}.json").write_text(
        json.dumps(note, ensure_ascii=False), encoding="utf-8"
    )

    config_manager = KnowledgeConfigManager()
    config_manager.update_config(
        {
            "vault_path": str(vault),
            "target_folder": "Pageboy/Inbox",
            "enabled": True,
            "auto_export": True,
        },
        db=db,
    )
    document = register_document_from_note(task_id, db=db, note_output_dir=note_dir)
    exporter = ObsidianExporter(config_manager=config_manager, note_output_dir=note_dir)
    result = exporter.export_document(document["document_id"], db=db)

    files = sorted(vault.rglob("*.md"))
    assert len(files) == 2, files
    summary = next(path for path in files if not path.stem.endswith("-原文"))
    verbatim = next(path for path in files if path.stem.endswith("-原文"))
    assert result["file_path"] == str(summary)
    assert result["verbatim_file_path"] == str(verbatim)

    summary_fm = yaml.safe_load(summary.read_text(encoding="utf-8").split("---\n")[1])
    verbatim_fm = yaml.safe_load(verbatim.read_text(encoding="utf-8").split("---\n")[1])
    assert summary_fm["pageboy_kind"] == "summary"
    assert summary_fm["pageboy_companion"] == f"[[{verbatim.stem}]]"
    assert verbatim_fm["pageboy_schema"] == "pageboy.verbatim/v1"
    assert verbatim_fm["pageboy_kind"] == "verbatim"
    assert verbatim_fm["pageboy_companion"] == f"[[{summary.stem}]]"
    assert verbatim_fm["verbatim_ratio"] == 0.86
    assert "环境与镜像构建" in verbatim.read_text(encoding="utf-8")
    assert summary.stem.endswith(slugify(document["title"]))


def test_obsidian_export_without_verbatim_only_writes_summary(tmp_path, db):
    vault = tmp_path / "vault"
    vault.mkdir()
    note_dir = tmp_path / "note_results"
    note_dir.mkdir(exist_ok=True)
    task_id = "task-export-summary-only"
    (note_dir / f"{task_id}.json").write_text(
        json.dumps(
            {
                "markdown": MARKDOWN.replace("暂无", "Docker 版本"),
                "transcript": {"language": "zh", "full_text": "", "segments": []},
                "audio_meta": {
                    "file_path": "",
                    "title": "仅总结",
                    "duration": 60,
                    "cover_url": "",
                    "platform": "bilibili",
                    "video_id": "v2",
                    "raw_info": {},
                    "media_type": "video",
                },
                "verbatim": {"status": "failed", "markdown": None, "error": "boom"},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    config_manager = KnowledgeConfigManager()
    config_manager.update_config(
        {"vault_path": str(vault), "enabled": True, "auto_export": True}, db=db
    )
    document = register_document_from_note(task_id, db=db, note_output_dir=note_dir)
    exporter = ObsidianExporter(config_manager=config_manager, note_output_dir=note_dir)
    result = exporter.export_document(document["document_id"], db=db)

    files = list(vault.rglob("*.md"))
    assert len(files) == 1
    assert result["verbatim_file_path"] == ""
    assert "书面原文未生成，仅导出总结" in result["message"]


def test_legal_dropped_interval_does_not_fail_retention():
    """合法声明删除的广告 / 重复区间不得计入保留率分母导致整块降级。"""
    from app.services.verbatim.blocks import VerbatimBlock
    from app.services.verbatim.generator import _effective_source
    from app.services.verbatim.prompts import PROMPT_VERSION

    ad = "点击主页链接购买系统课程，私信领取优惠券，名额有限先到先得，";
    ad = ad * 4 + "更多详情请看频道主页置顶。"
    sentences = list(SENTENCES)
    segments = [
        TranscriptSegment(start=0, end=10, text=sentences[0]),
        TranscriptSegment(start=10, end=20, text=sentences[1]),
        TranscriptSegment(start=20, end=30, text=ad),
        TranscriptSegment(start=30, end=40, text=sentences[2]),
        TranscriptSegment(start=40, end=50, text=sentences[3]),
        TranscriptSegment(start=50, end=60, text=sentences[4]),
    ]
    block = VerbatimBlock(index=0, start=0, end=60, segments=segments)
    dropped = [{"start": "00:20", "end": "00:30", "category": "ad", "note": "广告"}]

    source, kept = _effective_source(block, dropped)
    assert len(kept) == 5
    assert ad not in source
    assert retention_ratio(block.source_text, "\n".join(sentences)) < 0.78
    assert retention_ratio(source, "\n".join(sentences)) >= 0.78

    payload = {
        "heading": "Docker 部署要点",
        "paragraphs": [
            {"ts": "00:00", "text": sentences[0]},
            {"ts": "00:10", "text": sentences[1]},
            {"ts": "00:30", "text": sentences[2]},
            {"ts": "00:40", "text": sentences[3]},
            {"ts": "00:50", "text": sentences[4]},
        ],
        "dropped": dropped,
        "uncertain": [],
    }
    full_transcript = TranscriptResult(
        language="zh",
        full_text="\n".join(seg.text for seg in segments),
        segments=segments,
    )
    generator = VerbatimGenerator(llm=FakeLLM([json.dumps(payload, ensure_ascii=False)]),
                                  transcript=full_transcript)
    result = generator.run()
    assert result.status == "ok"
    assert result.degraded_blocks == []
    assert result.prompt_version == PROMPT_VERSION

