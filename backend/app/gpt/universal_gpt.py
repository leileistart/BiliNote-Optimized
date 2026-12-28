from dataclasses import dataclass
from app.gpt.base import GPT
from app.gpt import prompt as _prompt
from app.gpt import prompt_builder as _prompt_builder

generate_base_prompt = _prompt_builder.generate_base_prompt
MERGE_PROMPT = _prompt.MERGE_PROMPT
from app.models.gpt_model import GPTSource
import os
import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path

from app.gpt.prompt import BASE_PROMPT, AI_SUM, SCREENSHOT, LINK, MERGE_PROMPT, COVERAGE_RETRY_PROMPT
from app.gpt.utils import fix_markdown
from app.gpt.request_chunker import RequestChunker
from app.gpt.token_budget import TokenBudget, estimate_messages_tokens
from app.gpt.coverage import CoverageChecker, describe_span, segment_span, summarize_missing_terms
from app.models.transcriber_model import TranscriptSegment
from datetime import timedelta
from typing import List, Optional

from app.utils.logger import get_logger

logger = get_logger(__name__)


class CompletionTruncatedError(RuntimeError):
    """模型输出撞到 max_tokens 上限，内容不完整，不能当成功继续下游流程。"""


@dataclass
class CompletionResult:
    text: str
    finish_reason: Optional[str] = None

    @property
    def truncated(self) -> bool:
        """输出撞到 max_tokens 上限：内容不完整，必须显式告知，不能当成功。"""
        return self.finish_reason == "length"


class UniversalGPT(GPT):
    def __init__(self, client, model: str, temperature: float = 0.7, provider: Optional[str] = None):
        self.client = client
        self.model = model
        self.temperature = temperature
        # provider 仅用于按「供应商/模型」查 token 预算与上下文窗口，不参与鉴权
        self.provider = provider
        self.screenshot = False
        self.link = False
        # 按模型上下文窗口算出输入/输出/余量预算，取代按字节数切块
        self.budget = TokenBudget.resolve(model=model, provider=provider)
        self.max_output_tokens = self.budget.max_output_tokens
        self.coverage = CoverageChecker.from_env()
        self.checkpoint_dir = Path(os.getenv("NOTE_OUTPUT_DIR", "note_results"))
        self.checkpoint_dir.mkdir(parents=True, exist_ok=True)
        # 初始化时缓存重试配置，避免每次请求重复读取环境变量
        self._max_retry_attempts = max(1, int(os.getenv("OPENAI_RETRY_ATTEMPTS", "3")))
        self._retry_base_backoff = float(os.getenv("OPENAI_RETRY_BACKOFF_SECONDS", "1.5"))
        # o1/o3/gpt-5 等推理模型只接受 max_completion_tokens
        self._use_max_completion_tokens = False
        self._merge_truncated = False
        # DeepSeek 默认可能开启思考模式，reasoning_content 计入输出 token；
        # 摘要类任务显式关闭，需要时可用 DEEPSEEK_THINKING_DISABLED=0 打开。
        self._thinking_disabled = os.getenv(
            "DEEPSEEK_THINKING_DISABLED", "1"
        ).strip().lower() not in {"0", "false", "no"}

    def _format_time(self, seconds: float) -> str:
        return str(timedelta(seconds=int(seconds)))[2:]

    def _build_segment_text(self, segments: List[TranscriptSegment]) -> str:
        return "\n".join(
            f"{self._format_time(seg.start)} - {seg.text.strip()}"
            for seg in segments
        )

    def ensure_segments_type(self, segments) -> List[TranscriptSegment]:
        return [TranscriptSegment(**seg) if isinstance(seg, dict) else seg for seg in segments]

    def create_messages(self, segments: List[TranscriptSegment], **kwargs):

        unified_prompt = getattr(_prompt_builder, "generate_unified_prompt", None)
        if kwargs.get('unified') and unified_prompt is not None:
            content_text = unified_prompt(
                title=kwargs.get('title'),
                segment_text=self._build_segment_text(segments),
                tags=kwargs.get('tags'),
                _format=kwargs.get('_format'),
                note_depth=kwargs.get('note_depth'),
                note_type=kwargs.get('note_type'),
            )
        else:
            content_text = generate_base_prompt(
                title=kwargs.get('title'),
                segment_text=self._build_segment_text(segments),
                tags=kwargs.get('tags'),
                _format=kwargs.get('_format'),
                style=kwargs.get('style'),
                extras=kwargs.get('extras'),
                note_type=kwargs.get('note_type'),
                note_style_type=kwargs.get('note_style_type'),
                note_depth=kwargs.get('note_depth'),
            )

        video_img_urls = kwargs.get('video_img_urls', [])

        content: list[dict] | str
        if video_img_urls:
            # 有截图时走 OpenAI 多模态 content 数组（text + image_url）
            content = [{"type": "text", "text": content_text}]
            for url in video_img_urls:
                content.append({
                    "type": "image_url",
                    "image_url": {
                        "url": url,
                        "detail": "auto"
                    }
                })
        else:
            # 纯文本场景退回 string content：DeepSeek deepseek-chat 等非多模态模型
            # 不识别 [{"type":"text",...}] 数组形态，会返回 invalid_request_error
            # （issue #282）。OpenAI 规范本身也允许 content 为 string。
            content = content_text

        messages = [{
            "role": "user",
            "content": content
        }]

        return messages

    def list_models(self):
        return self.client.models.list()

    def _build_merge_messages(self, partials: list, unified: bool = False) -> list:
        merge_prompt = (
            getattr(_prompt, "UNIFIED_MERGE_PROMPT", MERGE_PROMPT)
            if unified else MERGE_PROMPT
        )
        merge_text = merge_prompt + "\n\n" + "\n\n---\n\n".join(partials)
        # 合并阶段没有图片，直接用 string content 兼容非多模态模型（issue #282）
        return [{
            "role": "user",
            "content": merge_text
        }]

    def _checkpoint_path(self, checkpoint_key: str) -> Path:
        safe_key = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in checkpoint_key)
        return self.checkpoint_dir / f"{safe_key}.gpt.checkpoint.json"

    def _build_source_signature(self, source: GPTSource) -> str:
        payload = {
            "model": self.model,
            "temperature": self.temperature,
            # 预算变化会改变切块边界，断点必须失效
            "token_budget": self.budget.describe(),
            "title": source.title,
            "tags": source.tags,
            "format": source._format,
            "style": source.style,
            "note_style_type": source.note_style_type,
            "note_depth": source.note_depth,
            "extras": source.extras,
            "note_type": source.note_type,
            "unified": getattr(source, "unified", False),
            "images": source.images or [],
            "video_img_urls": source.video_img_urls or [],
            "segments": [
                {
                    "start": getattr(seg, "start", None),
                    "end": getattr(seg, "end", None),
                    "text": getattr(seg, "text", "")
                }
                for seg in source.segment
            ],
        }
        raw = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def _load_checkpoint(self, checkpoint_key: str, source_signature: str) -> dict | None:
        path = self._checkpoint_path(checkpoint_key)
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if data.get("source_signature") != source_signature:
                self._safe_unlink(path)
                return None
            return data
        except Exception:
            self._safe_unlink(path)
            return None

    def _save_checkpoint(self, checkpoint_key: str, source_signature: str, partials: list, phase: str) -> None:
        path = self._checkpoint_path(checkpoint_key)
        data = {
            "version": 1,
            "source_signature": source_signature,
            "phase": phase,
            "partials": partials,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        tmp_path = path.with_suffix(".tmp")
        tmp_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp_path.replace(path)

    def _clear_checkpoint(self, checkpoint_key: str) -> None:
        self._safe_unlink(self._checkpoint_path(checkpoint_key))

    @staticmethod
    def _safe_unlink(path) -> None:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass

    @staticmethod
    def _is_insufficient_quota_error(exc: Exception) -> bool:
        raw = str(exc)
        return (
            "insufficient_user_quota" in raw
            or "预扣费额度失败" in raw
            or "insufficient quota" in raw.lower()
        )

    @staticmethod
    def _is_retryable_error(exc: Exception) -> bool:
        raw = str(exc).lower()
        retryable_tokens = (
            "error code: 524",
            "bad_response_status_code",
            "timed out",
            "timeout",
            "rate limit",
            "error code: 429",
            "error code: 500",
            "error code: 502",
            "error code: 503",
            "error code: 504",
            "apiconnectionerror",
            "connection error",
            "service unavailable",
        )
        if any(token in raw for token in retryable_tokens):
            return True

        # OpenRouter 等免费模型在高负载或响应被截断时，会返回无法解析的 JSON；
        # 这种错误通常是瞬时的，重试往往能解决。
        if isinstance(exc, json.JSONDecodeError):
            return True

        status = getattr(exc, "status_code", None) or getattr(exc, "status", None)
        return status in {408, 409, 429, 500, 502, 503, 504, 524}

    @staticmethod
    def _is_temperature_unsupported_error(exc: Exception) -> bool:
        """OpenAI o1/o3/gpt-5 系列等新模型不接受自定义 temperature，
        只允许默认值 1，传 0.7 会报 `'temperature' does not support 0.7 ...`。"""
        raw = str(exc).lower()
        return "temperature" in raw and (
            "does not support" in raw
            or "unsupported_value" in raw
            or "only the default" in raw
        )

    @staticmethod
    def _is_max_tokens_unsupported_error(exc: Exception) -> bool:
        """o1/o3/gpt-5 等推理模型不接受 max_tokens，要求改用 max_completion_tokens。"""
        raw = str(exc).lower()
        if "max_tokens" not in raw:
            return False
        return (
            "max_completion_tokens" in raw
            or "not supported" in raw
            or "unsupported" in raw
            or "unrecognized" in raw
        )

    def _is_deepseek_model(self) -> bool:
        """只按模型名识别 DeepSeek：thinking 是模型专属参数，不能按供应商名误加。"""
        return (self.model or "").lower().startswith("deepseek-")

    @staticmethod
    def _is_thinking_unsupported_error(exc: Exception) -> bool:
        """兼容网关不认 extra_body.thinking 时，去掉该参数重试，不影响主流程。"""
        raw = str(exc).lower()
        if (
            "thinking" not in raw
            and "extra_body" not in raw
            and "unexpected keyword argument" not in raw
        ):
            return False
        return any(
            token in raw
            for token in (
                "not supported",
                "unsupported",
                "unrecognized",
                "unknown",
                "invalid",
                "unexpected",
                "400",
            )
        )

    @staticmethod
    def _finish_reason(response) -> Optional[str]:
        try:
            return response.choices[0].finish_reason
        except (AttributeError, IndexError, TypeError):
            return None

    def _request_kwargs(self, messages: list, stream: bool, with_temperature: bool) -> dict:
        kwargs = {
            "model": self.model,
            "messages": messages,
            "stream": stream,
        }
        if self._use_max_completion_tokens:
            kwargs["max_completion_tokens"] = self.max_output_tokens
        else:
            kwargs["max_tokens"] = self.max_output_tokens
        if with_temperature:
            kwargs["temperature"] = self.temperature
        if self._thinking_disabled and self._is_deepseek_model():
            kwargs["extra_body"] = {"thinking": {"type": "disabled"}}
        return kwargs

    def _do_create(self, messages: list, stream: bool = False):
        """单次调用。如果模型拒绝自定义 temperature / max_tokens，就地换参数再试一次
        （不消耗外层的重试次数预算），仍失败则把异常抛给外层重试逻辑。

        max_tokens 显式限制输出长度：不设上限时模型可能一直写到被服务端截断，
        既有超时风险，也会让「输出被截断」变成不可观测的静默失败。

        :param stream: True 时返回可迭代的 Stream 对象而非完整响应。
            注意 stream=True 时 HTTP 层错误要等到迭代时才抛出，不会在这里被捕获，
            因此流式调用方需要自己处理迭代期间的异常。
        """
        try:
            return self.client.chat.completions.create(**self._request_kwargs(messages, stream, True))
        except Exception as exc:
            if self._thinking_disabled and self._is_thinking_unsupported_error(exc):
                logger.warning(
                    f"[universal_gpt] 模型 {self.model} 不接受 thinking 参数，改用默认模式重试"
                )
                self._thinking_disabled = False
                return self._do_create(messages, stream=stream)
            if self._is_max_tokens_unsupported_error(exc) and not self._use_max_completion_tokens:
                logger.warning(
                    f"[universal_gpt] 模型 {self.model} 不接受 max_tokens，改用 max_completion_tokens"
                )
                self._use_max_completion_tokens = True
                return self._do_create(messages, stream=stream)
            if self._is_temperature_unsupported_error(exc):
                logger.warning(f"[universal_gpt] 模型 {self.model} 不支持自定义 temperature，改用默认值重试")
                return self.client.chat.completions.create(**self._request_kwargs(messages, stream, False))
            raise

    def _stream_once(self, messages: list, on_chunk) -> CompletionResult:
        """执行一次流式请求：逐块回调 on_chunk，同时拼出完整内容返回。

        回调异常被吞掉并记录，绝不让前端的一个渲染错误打断后端生成。
        """
        buf: list[str] = []
        finish_reason: Optional[str] = None
        stream = self._do_create(messages, stream=True)
        for event in stream:
            try:
                choice = event.choices[0]
            except (AttributeError, IndexError, TypeError):
                continue
            reason = getattr(choice, "finish_reason", None)
            if reason:
                finish_reason = reason
            delta = getattr(choice, "delta", None)
            delta = getattr(delta, "content", None) if delta is not None else None
            if not delta:
                continue
            buf.append(delta)
            if on_chunk:
                try:
                    on_chunk(delta)
                except Exception as cb_exc:
                    logger.warning(f"[universal_gpt] on_chunk 回调异常（已忽略）：{cb_exc}")
        return CompletionResult(text="".join(buf).strip(), finish_reason=finish_reason)

    def _chat_completion_create_stream(self, messages: list, on_chunk) -> CompletionResult:
        """流式版 chat completion。

        与同步版的差异：只尝试一次流式。若失败且错误可重试，则退回同步重试，
        且重试期间**不再回调**——否则同一段文字会被重复推给前端，出现"写了两遍"。
        """
        try:
            return self._stream_once(messages, on_chunk)
        except Exception as exc:
            if not self._is_retryable_error(exc):
                raise
            logger.warning(
                f"[universal_gpt] 流式调用失败，退回同步重试：{type(exc).__name__}: {exc}"
            )
            response = self._chat_completion_create(messages)
            return CompletionResult(
                text=response.choices[0].message.content.strip(),
                finish_reason=self._finish_reason(response),
            )

    def _chat_completion_create(self, messages: list):
        last_exc = None
        for attempt in range(self._max_retry_attempts):
            try:
                return self._do_create(messages)
            except Exception as exc:
                last_exc = exc
                if attempt == self._max_retry_attempts - 1 or not self._is_retryable_error(exc):
                    raise
                sleep_seconds = self._retry_base_backoff * (2 ** attempt)
                time.sleep(sleep_seconds)

        if last_exc is not None:
            raise last_exc
        raise RuntimeError("chat completion failed without exception")

    def _retry_chunk_for_coverage(
        self,
        messages: list,
        previous_text: str,
        coverage,
    ) -> Optional[CompletionResult]:
        """覆盖率不足时重跑该块：把「缺口清单」作为追加指令，要求整份重写。

        重跑走同步调用，不推流：否则前端会先看到旧版本、再看到整段重写，
        用户会以为同一节内容写了两遍。
        """
        terms = summarize_missing_terms(coverage.missing_terms, limit=12)
        if not terms:
            terms = "（未识别到具体术语，请重新完整阅读该段转写，不要省略细节）"
        prompt = COVERAGE_RETRY_PROMPT.format(span=describe_span(coverage.span), terms=terms)
        retry_messages = list(messages) + [
            {"role": "assistant", "content": previous_text or "（空）"},
            {"role": "user", "content": prompt},
        ]
        logger.warning(
            f"[universal_gpt] 覆盖率不足，重跑时间段 {describe_span(coverage.span)}"
            f"（术语覆盖 {coverage.term_coverage:.0%}，时间标记覆盖 {coverage.time_covered}）"
        )
        try:
            response = self._chat_completion_create(retry_messages)
        except Exception as exc:
            logger.warning(f"[universal_gpt] 覆盖率补漏重跑失败，保留原输出并标注：{exc}")
            return None
        return CompletionResult(
            text=response.choices[0].message.content.strip(),
            finish_reason=self._finish_reason(response),
        )

    def complete_text(
        self,
        messages: list,
        model: str | None = None,
        temperature: float | None = None,
    ) -> str:
        """纯文本补全接口，供长视频分层摘要流水线使用。

        复用现有的重试、限流退避与 temperature 兼容逻辑；允许按质量档位
        临时切换模型 / 温度，调用结束后恢复原配置。
        """
        original_model = self.model
        original_temperature = self.temperature
        try:
            if model:
                self.model = model
            if temperature is not None:
                self.temperature = temperature
            response = self._chat_completion_create(messages)
            if self._finish_reason(response) == "length":
                raise CompletionTruncatedError(
                    f"模型 {self.model} 输出达到 max_tokens={self.max_output_tokens} 上限，"
                    "本次结果不完整，已终止以避免把截断内容当成功"
                )
            return response.choices[0].message.content.strip()
        finally:
            self.model = original_model
            self.temperature = original_temperature

    def _merge_partials(
        self,
        partials: list,
        checkpoint_key: str | None,
        source_signature: str | None,
        unified: bool = False,
    ) -> str:
        self._merge_truncated = False

        def build_messages(texts, *_args, **_kwargs):
            return self._build_merge_messages(texts, unified=unified)

        merge_chunker = RequestChunker(
            lambda *_args, **_kwargs: [],
            self.budget.input_tokens,
            estimate_messages_tokens,
        )

        current_partials = list(partials)
        while len(current_partials) > 1:
            groups = merge_chunker.group_texts_by_budget(current_partials, build_messages)
            new_partials = []
            for group_idx, group in enumerate(groups):
                messages = build_messages(group)
                try:
                    response = self._chat_completion_create(messages)
                except Exception as exc:
                    if checkpoint_key and source_signature:
                        self._save_checkpoint(checkpoint_key, source_signature, current_partials, "merge")
                    raise

                if self._finish_reason(response) == "length":
                    logger.warning(
                        f"[universal_gpt] 合并输出达到 max_tokens={self.max_output_tokens} 上限，结果可能不完整"
                    )
                    self._merge_truncated = True
                new_partials.append(response.choices[0].message.content.strip())

                if checkpoint_key and source_signature:
                    remaining_partials = []
                    for remaining_group in groups[group_idx + 1:]:
                        remaining_partials.extend(remaining_group)
                    resumable_partials = new_partials + remaining_partials
                    self._save_checkpoint(checkpoint_key, source_signature, resumable_partials, "merge")

            current_partials = new_partials

        return current_partials[0]

    @staticmethod
    def _expect_timestamps(source: GPTSource) -> bool:
        """用户要求了原片跳转/截图时，笔记里才应该有 *Content-[mm:ss] 之类标记。"""
        formats = source._format or []
        return bool(source.link or source.screenshot or "link" in formats or "screenshot" in formats)

    def _collect_coverage_problems(self, coverage, expect_timestamps: bool) -> List[str]:
        if not self.coverage.needs_annotation(coverage):
            return []
        problems = []
        span = describe_span(coverage.span)
        if expect_timestamps and coverage.time_covered is False:
            problems.append(f"时间段 {span} 缺少时间标记，该段可能被截断或未写入笔记")
        if coverage.missing_terms and coverage.term_coverage < self.coverage.annotate_term_threshold:
            missing = summarize_missing_terms(coverage.missing_terms)
            problems.append(f"时间段 {span} 可能遗漏关键实体/术语：{missing}")
        return problems

    def summarize(self, source: GPTSource, on_chunk=None) -> str:
        """生成笔记。

        :param on_chunk: 可选的流式回调，签名 (text: str) -> None。
            传入时走流式调用，模型每产出一段文字就回调一次，用于实时推给前端；
            不传时完全走原有的同步逻辑，行为与改造前完全一致（零回归风险）。

            注意：多分段合并（_merge_partials）阶段不做流式回调——
            那段是把各分段笔记再整理一遍，逐字推给前端会让用户看到内容"推翻重写"。
        """
        self.screenshot = source.screenshot
        self.link = source.link
        source.segment = self.ensure_segments_type(source.segment)
        checkpoint_key = source.checkpoint_key
        source_signature = self._build_source_signature(source) if checkpoint_key else None
        expect_timestamps = self._expect_timestamps(source)

        def message_builder(segments, image_urls, **kwargs):
            return self.create_messages(segments, video_img_urls=image_urls, **kwargs)

        chunker = RequestChunker(message_builder, self.budget.input_tokens, estimate_messages_tokens)

        try:
            chunks = chunker.chunk(
                source.segment,
                source.video_img_urls or [],
                title=source.title,
                tags=source.tags,
                _format=source._format,
                style=source.style,
                extras=source.extras,
                note_type=source.note_type,
                note_style_type=source.note_style_type,
                note_depth=source.note_depth,
            )
        except ValueError:
            chunks = chunker.chunk(
                source.segment,
                [],
                title=source.title,
                tags=source.tags,
                _format=source._format,
                style=source.style,
                extras=source.extras,
                note_type=source.note_type,
                note_style_type=source.note_style_type,
                note_depth=source.note_depth,
            )

        partials = []
        if checkpoint_key and source_signature:
            checkpoint = self._load_checkpoint(checkpoint_key, source_signature)
            if checkpoint and isinstance(checkpoint.get("partials"), list):
                partials = checkpoint["partials"]

        if len(partials) > len(chunks):
            partials = []

        chunk_spans = [segment_span(chunk.segments) for chunk in chunks]
        problems: List[str] = []

        for chunk, span in zip(chunks[len(partials):], chunk_spans[len(partials):]):
            messages = self.create_messages(
                chunk.segments,
                title=source.title,
                tags=source.tags,
                video_img_urls=chunk.image_urls,
                _format=source._format,
                style=source.style,
                extras=source.extras,
                note_type=source.note_type,
                note_style_type=source.note_style_type,
                note_depth=source.note_depth,
                unified=getattr(source, "unified", False),
            )
            try:
                if on_chunk:
                    result = self._chat_completion_create_stream(messages, on_chunk)
                else:
                    response = self._chat_completion_create(messages)
                    result = CompletionResult(
                        text=response.choices[0].message.content.strip(),
                        finish_reason=self._finish_reason(response),
                    )
            except Exception as exc:
                if checkpoint_key and source_signature:
                    self._save_checkpoint(checkpoint_key, source_signature, partials, "summarize")
                raise

            truncated = result.truncated
            response_text = result.text

            coverage = self.coverage.check_chunk(chunk.segments, response_text, expect_timestamps)
            retries = 0
            # 统一链路不做覆盖率补写重跑：宁可标注缺口，也不为补漏再烧一次整块输入
            max_coverage_retries = 0 if getattr(source, "unified", False) else self.coverage.max_retries
            while self.coverage.should_retry(coverage) and retries < max_coverage_retries:
                retries += 1
                retry_result = self._retry_chunk_for_coverage(messages, response_text, coverage)
                if retry_result is None:
                    break
                truncated = retry_result.truncated
                response_text = retry_result.text
                coverage = self.coverage.check_chunk(chunk.segments, response_text, expect_timestamps)

            span_text = describe_span(span)
            if truncated:
                problems.append(
                    f"时间段 {span_text} 的输出达到 max_tokens={self.max_output_tokens} 上限，内容可能被截断"
                )
            problems.extend(self._collect_coverage_problems(coverage, expect_timestamps))

            partials.append(response_text)
            if checkpoint_key and source_signature:
                self._save_checkpoint(checkpoint_key, source_signature, partials, "summarize")

        if len(partials) == 1:
            markdown = partials[0]
        else:
            markdown = self._merge_partials(
                partials, checkpoint_key, source_signature,
                unified=getattr(source, "unified", False),
            )
            if self._merge_truncated:
                problems.append(
                    f"合并阶段输出达到 max_tokens={self.max_output_tokens} 上限，最终笔记可能不完整"
                )

        if self.coverage.enabled:
            final = self.coverage.check_final(
                source.segment,
                markdown,
                chunk_spans=chunk_spans,
                expect_timestamps=expect_timestamps,
            )
            for missing_span in final.missing_spans:
                problems.append(
                    f"时间段 {describe_span(missing_span)} 在笔记中没有对应内容，可能被截断或遗漏"
                )
            # 合并可能丢掉部分实体，这里对最终笔记再复查一次全局覆盖率
            if final.term_coverage < self.coverage.annotate_term_threshold and final.missing_terms:
                problems.append(
                    f"关键实体/术语可能缺失：{summarize_missing_terms(final.missing_terms)}"
                )
        markdown = self.coverage.annotate(markdown, problems)

        if checkpoint_key:
            self._clear_checkpoint(checkpoint_key)
        return markdown
