import importlib.util
import pathlib
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[1]


def _load_module(name, relative_path):
    module_path = ROOT / relative_path
    spec = importlib.util.spec_from_file_location(name, module_path)
    if spec is None or spec.loader is None:
        raise ImportError(f"{name} module spec not found")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


url_parser = _load_module("url_parser", pathlib.Path("app") / "utils" / "url_parser.py")
video_url_validator = _load_module(
    "video_url_validator",
    pathlib.Path("app") / "validators" / "video_url_validator.py",
)


class TestVideoUrlSupport(unittest.TestCase):
    def test_extract_youtube_video_id_from_supported_url_shapes(self):
        expected_id = "dQw4w9WgXcQ"

        cases = [
            f"https://www.youtube.com/watch?v={expected_id}",
            f"https://youtu.be/{expected_id}",
            f"https://www.youtube.com/shorts/{expected_id}",
        ]

        for url in cases:
            with self.subTest(url=url):
                self.assertEqual(
                    url_parser.extract_video_id(url, "youtube"),
                    expected_id,
                )

    def test_accepts_youtube_shorts_url(self):
        url = "https://www.youtube.com/shorts/dQw4w9WgXcQ"

        self.assertTrue(video_url_validator.is_supported_video_url(url))


NOTE_ID = "65f0a1b2c3d4e5f60718293a"
EID = "65f0a1b2c3d4e5f60718293b"


class TestSixPlatformSupport(unittest.TestCase):
    """六类平台链接的识别与白名单（小红书 / 小宇宙接入后）。"""

    def test_detect_platform_covers_six_platforms(self):
        cases = [
            ("https://www.bilibili.com/video/BV1xx411c7mD", "bilibili"),
            ("https://youtu.be/dQw4w9WgXcQ", "youtube"),
            ("https://www.douyin.com/video/7300000000000000000", "douyin"),
            ("https://v.kuaishou.com/short-video/3xabc123", "kuaishou"),
            (f"https://www.xiaohongshu.com/explore/{NOTE_ID}?xsec_token=AB", "xiaohongshu"),
            (f"https://www.xiaoyuzhoufm.com/episode/{EID}", "xiaoyuzhou"),
        ]

        for url, expected in cases:
            with self.subTest(url=url):
                self.assertEqual(url_parser.detect_platform(url), expected)

    def test_detect_platform_returns_none_for_unknown_host(self):
        self.assertIsNone(url_parser.detect_platform("https://example.com/video/123"))
        self.assertIsNone(url_parser.detect_platform("not-a-url"))

    def test_short_link_hosts_are_supported(self):
        for url in (
            "https://xhslink.com/a/abcdef",
            "https://xhslink.cn/a/abcdef",
            "https://xyzfm.link/abcdef",
            "https://b23.tv/abcdef",
        ):
            with self.subTest(url=url):
                self.assertTrue(video_url_validator.is_supported_video_url(url))

    def test_xiaohongshu_and_xiaoyuzhou_pages_are_supported(self):
        supported = [
            f"https://www.xiaohongshu.com/explore/{NOTE_ID}?xsec_token=AB",
            f"https://www.xiaohongshu.com/discovery/item/{NOTE_ID}",
            f"https://www.xiaoyuzhoufm.com/episode/{EID}",
            "https://www.xiaoyuzhoufm.com/podcast/abc123",
        ]
        for url in supported:
            with self.subTest(url=url):
                self.assertTrue(video_url_validator.is_supported_video_url(url))

    def test_unknown_links_are_still_rejected(self):
        for url in (
            "https://example.com/video/123",
            "https://vimeo.com/123456",
            "https://evil.example.com/?redirect=xiaohongshu.com",
        ):
            with self.subTest(url=url):
                self.assertFalse(video_url_validator.is_supported_video_url(url))

    def test_extract_video_id_for_new_platforms(self):
        self.assertEqual(
            url_parser.extract_video_id(f"https://www.xiaohongshu.com/explore/{NOTE_ID}", "xiaohongshu"),
            NOTE_ID,
        )
        self.assertEqual(
            url_parser.extract_video_id(f"https://www.xiaoyuzhoufm.com/episode/{EID}", "xiaoyuzhou"),
            EID,
        )


if __name__ == "__main__":
    unittest.main()
