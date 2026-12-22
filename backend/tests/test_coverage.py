import importlib.util
import pathlib
import unittest
from dataclasses import dataclass

ROOT = pathlib.Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "app" / "gpt" / "coverage.py"


def _load():
    spec = importlib.util.spec_from_file_location("coverage_under_test", MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


coverage_mod = _load()
CoverageChecker = coverage_mod.CoverageChecker
compute_term_coverage = coverage_mod.compute_term_coverage
extract_key_terms = coverage_mod.extract_key_terms
extract_marker_seconds = coverage_mod.extract_marker_seconds


@dataclass
class DummySeg:
    start: float
    end: float
    text: str


class TestMarkerExtraction(unittest.TestCase):
    def test_mm_ss_and_hh_mm_ss(self):
        text = "标题 *Content-[01:23] 后面 *Screenshot-[1:02:03]"
        self.assertEqual(extract_marker_seconds(text), [83, 3723])

    def test_ignores_host_port_and_dates(self):
        text = "服务在 127.0.0.1:8000 上，发布于 2023-05-01"
        self.assertEqual(extract_marker_seconds(text), [])


class TestKeyTerms(unittest.TestCase):
    def test_extracts_terms_numbers_and_ranks_by_frequency(self):
        text = "Transformer 模型很好用，Transformer 很强。GPT-4 准确率 95%。2019 年发布，共 3 个。"
        terms = extract_key_terms(text)
        self.assertEqual(terms[0], "Transformer")
        self.assertIn("GPT-4", terms)
        self.assertIn("95%", terms)
        self.assertIn("2019", terms)
        self.assertNotIn("3", terms)

    def test_drops_english_stopwords(self):
        terms = extract_key_terms("the and for with you your are was were this that")
        self.assertEqual(terms, [])

    def test_respects_limit(self):
        text = " ".join(f"Term{i}" for i in range(50))
        self.assertEqual(len(extract_key_terms(text, limit=10)), 10)


class TestTermCoverage(unittest.TestCase):
    def test_detects_missing_terms(self):
        source = "Transformer 在 2023 年发布，准确率 95%。"
        output = "## 笔记\n只是一段总结。"
        ratio, missing = compute_term_coverage(source, output)
        self.assertEqual(ratio, 0.0)
        self.assertEqual(set(missing), {"Transformer", "2023", "95%"})

    def test_full_coverage(self):
        source = "Transformer 在 2023 年发布，准确率 95%。"
        output = "Transformer 于 2023 年发布，准确率 95%。"
        ratio, missing = compute_term_coverage(source, output)
        self.assertEqual(ratio, 1.0)
        self.assertEqual(missing, [])

    def test_numbers_respect_digit_boundaries(self):
        source = "版本 2000 发布"
        ratio, missing = compute_term_coverage(source, "版本 12000 发布")
        self.assertEqual(missing, ["2000"])
        self.assertEqual(ratio, 0.0)

    def test_no_terms_means_covered(self):
        self.assertEqual(compute_term_coverage("", "随便"), (1.0, []))


class TestChunkCoverage(unittest.TestCase):
    def setUp(self):
        self.checker = CoverageChecker(marker_tolerance_seconds=30)

    def test_time_marker_inside_span_is_covered(self):
        segments = [DummySeg(0, 60, "Transformer 在 2023 年发布。")]
        cov = self.checker.check_chunk(segments, "## x *Content-[00:30]\nTransformer 2023", expect_timestamps=True)
        self.assertTrue(cov.time_covered)
        self.assertEqual(cov.term_coverage, 1.0)
        self.assertFalse(self.checker.should_retry(cov))

    def test_missing_marker_triggers_retry_and_annotation(self):
        segments = [DummySeg(120, 180, "Transformer 在 2023 年发布。")]
        cov = self.checker.check_chunk(segments, "## 笔记\n没有时间标记也没有术语", expect_timestamps=True)
        self.assertFalse(cov.time_covered)
        self.assertTrue(self.checker.should_retry(cov))
        self.assertTrue(self.checker.needs_annotation(cov))

    def test_terms_missing_below_retry_threshold(self):
        segments = [DummySeg(0, 60, "Transformer GPT-4 BERT 2023 95%")]
        cov = self.checker.check_chunk(segments, "提到了 Transformer 和 2023", expect_timestamps=False)
        self.assertIsNone(cov.time_covered)
        self.assertLess(cov.term_coverage, 0.8)
        self.assertTrue(self.checker.should_retry(cov))

    def test_terms_missing_above_annotate_threshold_is_not_annotated(self):
        segments = [DummySeg(0, 60, "Transformer GPT-4 BERT 2023 95% LLM RAG")]
        cov = self.checker.check_chunk(
            segments, "Transformer GPT-4 BERT 2023 95% LLM", expect_timestamps=False
        )
        # 6/7 ≈ 0.857：高于重跑阈值（0.6）与标注阈值（0.5）
        self.assertGreaterEqual(cov.term_coverage, 0.6)
        self.assertFalse(self.checker.should_retry(cov))
        self.assertFalse(self.checker.needs_annotation(cov))


class TestFinalCoverage(unittest.TestCase):
    def setUp(self):
        self.checker = CoverageChecker(marker_tolerance_seconds=30)

    def test_missing_spans_reported_and_merged(self):
        segments = [
            DummySeg(0, 60, "Transformer GPT-4"),
            DummySeg(60, 120, "BERT 2023"),
            DummySeg(120, 180, "RAG 95%"),
        ]
        markdown = "## 开头 *Content-[00:10]\nTransformer GPT-4 BERT 2023"
        final = self.checker.check_final(
            segments, markdown, chunk_spans=[(0, 60), (60, 120), (120, 180)], expect_timestamps=True
        )
        # 00:10 只能覆盖第一块；后两块连续缺失，合并成一段上报
        self.assertEqual(final.missing_spans, [(60, 180)])

    def test_no_timestamp_expectation_skips_span_check(self):
        segments = [DummySeg(0, 60, "Transformer")]
        final = self.checker.check_final(segments, "Transformer", chunk_spans=[(0, 60)], expect_timestamps=False)
        self.assertEqual(final.missing_spans, [])

    def test_global_term_coverage(self):
        segments = [DummySeg(0, 60, "Transformer 在 2023 年发布，准确率 95%。")]
        final = self.checker.check_final(segments, "Transformer", chunk_spans=[(0, 60)])
        self.assertLess(final.term_coverage, 1.0)
        self.assertEqual(set(final.missing_terms), {"2023", "95%"})


class TestAnnotation(unittest.TestCase):
    def test_annotation_is_explicit_and_deduped(self):
        markdown = "## 笔记\n正文"
        result = CoverageChecker.annotate(markdown, ["时间段 00:10–01:00 缺少内容", "时间段 00:10–01:00 缺少内容"])
        self.assertTrue(result.startswith(markdown))
        self.assertIn("## 覆盖率提示", result)
        self.assertEqual(result.count("00:10–01:00"), 1)

    def test_no_problems_keeps_markdown(self):
        self.assertEqual(CoverageChecker.annotate("正文", []), "正文")


class TestFromEnv(unittest.TestCase):
    def test_disable_and_thresholds(self):
        checker = CoverageChecker.from_env(
            {"LLM_COVERAGE_ENABLED": "0", "LLM_COVERAGE_MAX_RETRIES": "3", "LLM_COVERAGE_RETRY_THRESHOLD": "0.5"}
        )
        self.assertFalse(checker.enabled)
        self.assertEqual(checker.max_retries, 3)
        self.assertAlmostEqual(checker.retry_term_threshold, 0.5)
        cov = coverage_mod.ChunkCoverage(span=(0, 10), term_coverage=0.0, time_covered=False)
        self.assertFalse(checker.should_retry(cov))
        self.assertFalse(checker.needs_annotation(cov))

    def test_invalid_values_fall_back(self):
        checker = CoverageChecker.from_env({"LLM_COVERAGE_MAX_RETRIES": "x", "LLM_COVERAGE_MARKER_TOLERANCE_SECONDS": "y"})
        self.assertEqual(checker.max_retries, coverage_mod.DEFAULT_MAX_RETRIES)
        self.assertEqual(checker.marker_tolerance_seconds, coverage_mod.DEFAULT_MARKER_TOLERANCE_SECONDS)


if __name__ == "__main__":
    unittest.main()
