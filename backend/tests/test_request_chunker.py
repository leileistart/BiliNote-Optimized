import importlib.util
import pathlib
import sys
import types
import unittest
from dataclasses import dataclass

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"{name} module spec not found")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


sys.modules.setdefault("app", types.ModuleType("app"))
sys.modules.setdefault("app.gpt", types.ModuleType("app.gpt"))
_load_module("app.gpt.token_budget", ROOT / "app" / "gpt" / "token_budget.py")
request_chunker = _load_module("app.gpt.request_chunker", ROOT / "app" / "gpt" / "request_chunker.py")
RequestChunker = request_chunker.RequestChunker


@dataclass
class DummySeg:
    start: float
    end: float
    text: str


def build_messages(segments, image_urls, **_):
    content = [{"type": "text", "text": "".join(s.text for s in segments)}]
    for url in image_urls:
        content.append({"type": "image_url", "image_url": {"url": url, "detail": "auto"}})
    return [{"role": "user", "content": content}]


def size_estimator(messages):
    size = 0
    for part in messages[0]["content"]:
        if part["type"] == "text":
            size += len(part["text"])
        else:
            size += len(part["image_url"]["url"])
    return size


class TestRequestChunker(unittest.TestCase):
    def test_chunk_segments_preserves_order_and_content(self):
        segments = [
            DummySeg(0, 1, "aaaa"),
            DummySeg(1, 2, "bbbb"),
            DummySeg(2, 3, "cccc"),
        ]
        chunker = RequestChunker(build_messages, max_tokens=8, token_estimator=size_estimator)
        chunks = chunker.chunk(segments, [])
        texts = ["".join(seg.text for seg in c.segments) for c in chunks]
        self.assertEqual("".join(texts), "aaaabbbbcccc")
        self.assertTrue(all(texts))

    def test_chunk_respects_token_budget(self):
        segments = [DummySeg(i, i + 1, "x" * 40) for i in range(20)]
        chunker = RequestChunker(build_messages, max_tokens=100, token_estimator=size_estimator)
        chunks = chunker.chunk(segments, [])
        for chunk in chunks:
            self.assertLessEqual(chunker._messages_size(chunk.segments, []), 100)

    def test_chunk_images_distributed_across_batches(self):
        segments = [DummySeg(0, 1, "aa")]
        images = ["i" * 6, "j" * 6, "k" * 6]
        chunker = RequestChunker(build_messages, max_tokens=10, token_estimator=size_estimator)
        chunks = chunker.chunk(segments, images)
        all_images = [img for c in chunks for img in c.image_urls]
        self.assertEqual(all_images, images)

    def test_chunk_images_are_not_front_loaded_when_multiple_segment_chunks(self):
        segments = [
            DummySeg(0, 1, "aaaaaa"),
            DummySeg(1, 2, "bbbbbb"),
            DummySeg(2, 3, "cccccc"),
        ]
        images = ["11111", "22222", "33333"]
        chunker = RequestChunker(build_messages, max_tokens=12, token_estimator=size_estimator)
        chunks = chunker.chunk(segments, images)

        self.assertGreaterEqual(len(chunks), 3)
        image_counts = [len(c.image_urls) for c in chunks]
        self.assertGreater(image_counts[1], 0)
        self.assertGreater(image_counts[2], 0)
        all_images = [img for c in chunks for img in c.image_urls]
        self.assertEqual(all_images, images)

    def test_split_oversized_segment(self):
        segments = [DummySeg(0, 1, "x" * 25)]
        chunker = RequestChunker(build_messages, max_tokens=10, token_estimator=size_estimator)
        chunks = chunker.chunk(segments, [])
        combined = "".join(seg.text for c in chunks for seg in c.segments)
        self.assertEqual(combined, "x" * 25)

    def test_split_oversized_segment_aligns_sentence_boundary(self):
        """超长段切开时优先落在句号之后，避免把一句话从中间切断。"""
        text = "甲乙丙丁。戊己庚辛。壬癸子丑。"
        segments = [DummySeg(0, 5, text)]
        chunker = RequestChunker(build_messages, max_tokens=8, token_estimator=size_estimator)
        chunks = chunker.chunk(segments, [])

        pieces = [seg.text for c in chunks for seg in c.segments]
        self.assertEqual("".join(pieces), text)
        self.assertGreater(len(pieces), 1)
        for piece in pieces[:-1]:
            self.assertTrue(
                piece.endswith(("。", "！", "？", "；", "\n")),
                f"切分点没有落在句子边界上: {piece!r}",
            )

    def test_default_estimator_uses_tokens_not_bytes(self):
        """默认估算器把长英文按 ~3 字符/token 折算，用 token 预算切块。"""
        long_text = "word " * 2000  # 10000 字符 ≈ 3333 token
        segments = [DummySeg(0, 1, long_text)]
        chunker = RequestChunker(build_messages, max_tokens=200)
        chunks = chunker.chunk(segments, [])
        self.assertGreater(len(chunks), 1)
        for chunk in chunks:
            self.assertLessEqual(chunker._messages_size(chunk.segments, []), 200)

    def test_group_texts_by_budget(self):
        chunker = RequestChunker(build_messages, max_tokens=10, token_estimator=size_estimator)

        def build_text_messages(texts, *_args, **_kwargs):
            content = [{"type": "text", "text": "".join(texts)}]
            return [{"role": "user", "content": content}]

        groups = chunker.group_texts_by_budget(["aaaaa", "bbbbb", "ccccc"], build_text_messages)
        self.assertEqual(groups, [["aaaaa", "bbbbb"], ["ccccc"]])


if __name__ == "__main__":
    unittest.main()
