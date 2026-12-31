"""
直接调用 B 站 player API 拿字幕，绕过 yt-dlp。

流程：
1. 从 URL 提 BV id（已有 utils.url_parser.extract_video_id）
2. 从 URL 提 p 参数（分 P 序号，已有 utils.url_parser.extract_bilibili_p_number）
3. GET /x/web-interface/view?bvid=BVxxx&p=N → 拿第 N 集的 cid
4. GET /x/player/wbi/v2?bvid=...&cid=...&wts=...&w_rid=... → 返回字幕轨
5. 同时解析人工字幕（subtitle.subtitles）与 AI 字幕（ai_subtitle / ai-zh /
   aisubtitle.hdslb.com 的 json 地址），按优先级选一条
6. fetch subtitle_url → JSON {body:[{from,to,content,...}]}
7. 解析为 TranscriptResult

B 站行为（2025 起）：
- player/wbi/v2 是 WBI 签名接口，请求需要 wts + w_rid；
- 未登录（没有 SESSDATA）时 subtitle.subtitles 恒为 []，
  并在 data.need_login_subtitle 标记「该视频字幕必须登录」；
- AI 字幕（lan=ai-zh，ai_type=1）也走同一个 subtitles 数组，地址在
  aisubtitle.hdslb.com，内容同样是 {body:[{from,to,content}]}。

因此这里的失败原因会被归类到 last_reason_code / last_reason，避免所有情况
都笼统地报「没有可用字幕」。
"""

import hashlib
import json
import re
import time
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import urlencode

import random

import requests

from app.models.transcriber_model import TranscriptResult, TranscriptSegment
from app.services.cookie_manager import CookieConfigManager
from app.utils.logger import get_logger
from app.utils.url_parser import extract_video_id, extract_bilibili_p_number, resolve_bilibili_short_url

logger = get_logger(__name__)

UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)
# 非 WBI 回退接口使用桌面端常见 UA，配合视频页 Referer 降低风控命中率
LEGACY_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
# WBI player API 被风控拦截时尝试这些错误码的回退接口
FORBIDDEN_CODES = frozenset({-403, -352, -412})
# 非 WBI 接口的 AI 字幕可能分批下发，最多补拉几轮并合并去重。
# FR-20（2.0）：固定 4 轮改为「刹车规则」——到片尾即停、无新增即停、轮间退避。
DEFAULT_MAX_ROUNDS = 3
DEFAULT_TAIL_MARGIN_S = 5
DEFAULT_ROUND_DELAY_MS = 400

# B 站 WBI 签名用的混淆表（bilibili-API-collect / 官方前端一致）
MIXIN_KEY_ENC_TAB = [
    46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35, 27, 43, 5, 49,
    33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13, 37, 48, 7, 16, 24, 55, 40,
    61, 26, 17, 0, 1, 60, 51, 30, 4, 22, 25, 54, 21, 56, 59, 6, 63, 57, 62, 11,
    36, 20, 34, 44, 52,
]

_WBI_KEY_TTL_SECONDS = 3600


def build_segments(body: Any) -> List[TranscriptSegment]:
    """把 B 站字幕 JSON 的 body 数组转成内部统一的 TranscriptSegment。

    兼容人工字幕与 AI 字幕（字段都是 from/to/content），也兼容少量
    start/end/text 变体，避免接口小改就直接解析失败。
    """
    if isinstance(body, dict):
        body = body.get("body") or body.get("subtitles") or []
    if not isinstance(body, list):
        return []

    segments: List[TranscriptSegment] = []
    for item in body:
        if not isinstance(item, dict):
            continue
        text = str(item.get("content") or item.get("text") or "").strip()
        if not text:
            continue
        start = _to_float(item.get("from", item.get("start", 0)))
        end = _to_float(item.get("to", item.get("end", 0)))
        if end and end < start:
            end = start
        segments.append(TranscriptSegment(start=start, end=end, text=text))
    return segments


def _to_float(value: Any) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _iter_dicts(obj: Any) -> Iterable[dict]:
    if isinstance(obj, dict):
        yield obj
        for value in obj.values():
            yield from _iter_dicts(value)
    elif isinstance(obj, list):
        for item in obj:
            yield from _iter_dicts(item)


class BilibiliSubtitleFetcher:
    """通过 B 站官方 API 直拉字幕。"""

    def __init__(self, cookie: Optional[str] = None):
        # cookie 显式传入（含空串）优先，便于离线测试；否则读用户配置
        self._cookie = cookie if cookie is not None else (CookieConfigManager().get("bilibili") or "")
        self._wbi_keys: Optional[Tuple[str, str]] = None
        self._wbi_keys_at: float = 0.0
        # 最近一次失败的结构化原因，供上层日志 / 测试断言
        self.last_reason_code: str = ""
        self.last_reason: str = ""
        self.last_track_type: str = ""
        self.need_login_subtitle: bool = False
        # 标记本次字幕轨来自哪个 player 接口：wbi / legacy / ''
        self._player_api: str = ""
        # 最近一次 view 接口拿到的视频时长（秒），用于「到片尾即停」刹车
        self.last_duration: Optional[float] = None

    # ---------------- 基础请求 ----------------

    def _headers(self, referer: Optional[str] = None, user_agent: Optional[str] = None) -> dict:
        h = {
            "User-Agent": user_agent or UA,
            "Referer": referer or "https://www.bilibili.com",
            "Origin": "https://www.bilibili.com",
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "zh-CN,zh;q=0.9",
        }
        if self._cookie:
            h["Cookie"] = self._cookie
        return h

    def _has_login_cookie(self) -> bool:
        return "SESSDATA=" in (self._cookie or "")

    def _fail(self, code: str, message: str) -> None:
        self.last_reason_code = code
        self.last_reason = message
        logger.warning(message)

    def _clear_reason(self) -> None:
        self.last_reason_code = ""
        self.last_reason = ""

    @staticmethod
    def _key_from_url(url: Optional[str]) -> str:
        if not url:
            return ""
        return str(url).rsplit("/", 1)[-1].split(".")[0]

    def _get_wbi_keys(self) -> Optional[Tuple[str, str]]:
        """从 nav 接口取 img_key + sub_key，带 1 小时缓存。"""
        now = time.time()
        if self._wbi_keys and now - self._wbi_keys_at < _WBI_KEY_TTL_SECONDS:
            return self._wbi_keys
        try:
            resp = requests.get(
                "https://api.bilibili.com/x/web-interface/nav",
                headers=self._headers(),
                timeout=10,
            )
            payload = resp.json()
        except Exception as exc:
            logger.warning(f"获取 WBI 密钥失败，将回退未签名请求：{exc}")
            return None
        wbi = (payload.get("data") or {}).get("wbi_img") or {}
        img_key = self._key_from_url(wbi.get("img_url"))
        sub_key = self._key_from_url(wbi.get("sub_url"))
        if not img_key or not sub_key:
            logger.warning("nav 接口未返回 wbi_img（无法生成 w_rid），将回退未签名请求")
            return None
        self._wbi_keys = (img_key, sub_key)
        self._wbi_keys_at = now
        return self._wbi_keys

    def _sign_wbi(self, params: Dict[str, Any]) -> Dict[str, Any]:
        """按现有 WBI 算法给 player/wbi/v2 参数签名；密钥不可用时原样返回。"""
        keys = self._get_wbi_keys()
        signed = {k: v for k, v in params.items() if v is not None}
        if not keys:
            return signed

        img_key, sub_key = keys
        orig = img_key + sub_key
        mixin_key = "".join(orig[i] for i in MIXIN_KEY_ENC_TAB)[:32]

        signed["wts"] = int(time.time())
        # WBI 要求过滤 value 里的 !'()* 字符
        cleaned = {
            k: re.sub(r"[!'()*]", "", str(v))
            for k, v in signed.items()
        }
        query = urlencode(dict(sorted(cleaned.items())))
        signed["w_rid"] = hashlib.md5((query + mixin_key).encode("utf-8")).hexdigest()
        return signed

    def _get_cid(self, bvid: str, p: Optional[int] = None) -> Optional[int]:
        url = "https://api.bilibili.com/x/web-interface/view"
        params = {"bvid": bvid}
        if p is not None and p >= 1:
            params["p"] = p
        try:
            resp = requests.get(url, params=params, headers=self._headers(), timeout=10)
            data = resp.json()
        except Exception as e:
            logger.warning(f"获取 cid 失败（view 接口请求异常）：{e}")
            return None
        if data.get("code") != 0:
            logger.warning(
                f"view 接口返回错误：code={data.get('code')}, "
                f"msg={data.get('message')}（bvid={bvid}）"
            )
            return None
        # 分 P 视频：data.pages[N-1] 对应第 N 集
        pages = data.get("data", {}).get("pages", [])
        view_data = data.get("data") or {}
        if pages:
            page_item = None
            if p is not None and 1 <= p <= len(pages):
                page_item = pages[p - 1]
                cid = page_item.get("cid")
                logger.info(f"分 P 视频: bvid={bvid} p={p} 共 {len(pages)} 集, 取第 {p} 集 cid={cid}")
            else:
                page_item = pages[0]
                cid = page_item.get("cid")
                logger.info(f"非分 P 或 p 无效: bvid={bvid} 取第 1 集 cid={cid}")
            # 分 P 视频时长取对应分 P 的；取不到再退整片时长
            try:
                self.last_duration = float(page_item.get("duration")) if page_item.get("duration") else None
            except (TypeError, ValueError):
                self.last_duration = None
            if self.last_duration is None:
                try:
                    self.last_duration = float(view_data.get("duration")) if view_data.get("duration") else None
                except (TypeError, ValueError):
                    self.last_duration = None
            return int(cid) if cid else None
        # 单集视频
        try:
            self.last_duration = float(view_data.get("duration")) if view_data.get("duration") else None
        except (TypeError, ValueError):
            self.last_duration = None
        cid = view_data.get("cid")
        return int(cid) if cid else None

    # ---------------- 字幕轨解析 ----------------

    @staticmethod
    def _collect_tracks(data: dict) -> List[dict]:
        """收集人工 + AI 字幕轨，兼容 ai_subtitle 字段与结构变更。"""
        subtitle = data.get("subtitle") if isinstance(data.get("subtitle"), dict) else {}
        tracks: List[dict] = []

        def add(value: Any) -> None:
            if isinstance(value, dict):
                tracks.append(value)
            elif isinstance(value, list):
                for item in value:
                    if isinstance(item, dict):
                        tracks.append(item)

        add(subtitle.get("subtitles"))
        add(subtitle.get("ai_subtitle"))
        add(subtitle.get("ai_subtitles"))
        add(data.get("ai_subtitle"))
        add(data.get("ai_subtitles"))

        # 结构变更兜底：任何带 subtitle_url 的 dict 都按字幕轨处理
        for obj in _iter_dicts(data):
            url = obj.get("subtitle_url")
            if isinstance(url, str) and url:
                tracks.append(obj)

        # 极端情况下字段改名：直接从原始 JSON 里找 aisubtitle 的 json 地址
        if not any(isinstance(t.get("subtitle_url"), str) and t.get("subtitle_url") for t in tracks):
            raw = json.dumps(data, ensure_ascii=False)
            for url in re.findall(r'(?:https?:)?//[^"\s\\]+\.json[^"\s\\]*', raw):
                if "aisubtitle" in url or "subtitle" in url:
                    tracks.append({"lan": "ai-zh", "ai_type": 1, "subtitle_url": url})

        unique: List[dict] = []
        seen = set()
        for track in tracks:
            key = (
                str(track.get("subtitle_url") or ""),
                str(track.get("lan") or ""),
                str(track.get("id") or track.get("id_str") or ""),
            )
            if key in seen:
                continue
            seen.add(key)
            unique.append(track)
        return unique

    @staticmethod
    def _track_url(track: dict) -> str:
        url = track.get("subtitle_url")
        return url if isinstance(url, str) else ""

    @staticmethod
    def _is_zh(track: dict) -> bool:
        lan = str(track.get("lan") or "").lower()
        return lan.startswith("zh") or lan.startswith("ai-zh")

    @staticmethod
    def is_ai_track(track: dict) -> bool:
        """AI 字幕判定：ai_type=1 / lan=ai-* / 地址在 aisubtitle 域名。"""
        lan = str(track.get("lan") or "").lower()
        url = str(track.get("subtitle_url") or "")
        return bool(track.get("ai_type")) or lan.startswith("ai-") or "aisubtitle" in url

    def _pick(self, tracks: List[dict]) -> Optional[dict]:
        """优先级：人工中文 > AI 中文 > 人工其它 > AI 其它 > 任意有地址的轨。"""
        if not tracks:
            return None

        def with_url(items: List[dict]) -> List[dict]:
            return [t for t in items if self._track_url(t)]

        manual = [t for t in tracks if not self.is_ai_track(t)]
        ai = [t for t in tracks if self.is_ai_track(t)]
        for group in (
            with_url([t for t in manual if self._is_zh(t)]),
            with_url([t for t in ai if self._is_zh(t)]),
            with_url(manual),
            with_url(ai),
        ):
            if group:
                return group[0]
        # 所有轨都没有地址时返回第一条，交给调用方报「轨存在但没地址」
        return tracks[0]

    def _list_subtitles_legacy(self, bvid: str, cid: int, quiet: bool = False) -> Optional[List[dict]]:
        """WBI player API 被风控 412 时，退到非签名 /x/player/v2 取字幕轨。

        实测同一份登录 Cookie 下，wbi/v2 可能返回 -412 request was banned，
        而 player/v2 仍正常返回 ai-zh 字幕轨；因此这里作为自动回退，不需要用户换 Cookie。
        """
        url = "https://api.bilibili.com/x/player/v2"
        headers = self._headers(
            referer=f"https://www.bilibili.com/video/{bvid}/",
            user_agent=LEGACY_UA,
        )
        try:
            resp = requests.get(url, params={"bvid": bvid, "cid": cid}, headers=headers, timeout=10)
            payload = resp.json()
        except Exception as e:
            logger.warning(f"回退 player/v2 请求失败（bvid={bvid}, cid={cid}）：{e}")
            return None
        if payload.get("code") != 0:
            logger.warning(
                f"回退 player/v2 返回错误：code={payload.get('code')}, "
                f"msg={payload.get('message')}（bvid={bvid}, cid={cid}）"
            )
            return None
        data = payload.get("data") or {}
        self.need_login_subtitle = bool(data.get("need_login_subtitle"))
        tracks = self._collect_tracks(data)
        self._player_api = "legacy"
        if tracks:
            self._clear_reason()
            if not quiet:
                logger.info(f"WBI player 被风控，回退 player/v2 拿到 {len(tracks)} 条字幕轨（bvid={bvid}）")
        return tracks

    def _list_subtitles(self, bvid: str, cid: int) -> List[dict]:
        url = "https://api.bilibili.com/x/player/wbi/v2"
        params = self._sign_wbi({"bvid": bvid, "cid": cid})
        try:
            resp = requests.get(url, params=params, headers=self._headers(), timeout=10)
        except Exception as e:
            self._fail("player_request_failed", f"player API 请求失败（bvid={bvid}, cid={cid}）：{e}")
            return []

        try:
            payload = resp.json()
        except Exception:
            self._fail(
                "player_invalid_json",
                f"player API 返回非 JSON（HTTP {getattr(resp, 'status_code', '?')}），"
                f"通常是被 B 站风控/412 拦截（bvid={bvid}, cid={cid}）",
            )
            return []

        code = payload.get("code")
        if code != 0:
            login_hint = "已带 Cookie" if self._has_login_cookie() else "未配置 Cookie"
            reason = (
                f"player API 返回错误：code={code}, msg={payload.get('message')}"
                f"（bvid={bvid}, cid={cid}, {login_hint}, WBI 签名="
                f"{'已附带' if 'w_rid' in params else '未生成'}）"
            )
            if code in FORBIDDEN_CODES:
                fallback = self._list_subtitles_legacy(bvid, cid)
                if fallback:
                    return fallback
            self._fail(
                "player_api_forbidden" if code in FORBIDDEN_CODES else "player_api_error",
                reason,
            )
            return []

        self._player_api = "wbi"
        data = payload.get("data") or {}
        self.need_login_subtitle = bool(data.get("need_login_subtitle"))
        tracks = self._collect_tracks(data)
        if tracks:
            return tracks

        subtitle_obj = data.get("subtitle")
        # 空字幕列表：必须区分「未登录」「登录失效」「视频本身没字幕」「接口结构变更」
        if self.need_login_subtitle and not self._has_login_cookie():
            self._fail(
                "login_required",
                f"该视频字幕需要登录态，但未配置 B 站 Cookie（SESSDATA），"
                f"B 站对匿名请求返回空字幕列表（bvid={bvid}, cid={cid}）",
            )
        elif self.need_login_subtitle:
            self._fail(
                "login_expired",
                f"该视频字幕需要登录态，已配置 Cookie 但接口仍返回空字幕列表，"
                f"可能 SESSDATA 已过期或无权限（bvid={bvid}, cid={cid}）",
            )
        elif not isinstance(subtitle_obj, dict):
            self._fail(
                "response_structure_changed",
                f"player API 正常返回，但 data 中缺少 subtitle 对象，"
                f"无法判断字幕类型（可能是接口结构变更，bvid={bvid}, cid={cid}）",
            )
        else:
            self._fail(
                "no_subtitle",
                f"player API 正常返回，但 subtitle.subtitles 为空："
                f"该视频确实没有人工/AI 字幕轨（bvid={bvid}, cid={cid}）",
            )
        return []

    # ---------------- 字幕内容 ----------------

    @staticmethod
    def _normalize_url(url: str) -> str:
        if url.startswith("//"):
            return "https:" + url
        return url

    def _refine_ai_segments(
        self,
        initial: List[TranscriptSegment],
        subtitle_url: str,
        referer: str,
        *,
        max_rounds: int,
        tail_margin_s: float,
        stop_on_no_new: bool,
        duration: Optional[float],
    ) -> Tuple[List[TranscriptSegment], int]:
        """AI 字幕补拉：JSON 可能分批下发，按刹车规则补拉合并去重。

        刹车规则（FR-20）：
        - 已有字幕最后一段的结束时间 ≥ 视频时长 − tail_margin_s → 视为到片尾，立即停；
        - 连续 1 轮无新增段 → 停；
        - 轮间退避随机 300–500ms；
        - 最多补拉 max_rounds 轮。
        返回 (合并后的分段, 实际补拉轮数)。
        """
        merged = {(round(s.start, 2), s.text): s for s in initial}
        rounds = 0
        while rounds < max(0, int(max_rounds)):
            # 刹车一：到片尾即停
            if duration and merged:
                last_end = max(s.end or s.start for s in merged.values())
                if last_end >= float(duration) - float(tail_margin_s):
                    logger.info(
                        f"AI 字幕已到片尾（末段 {last_end:.1f}s / 时长 {duration:.0f}s），停止补拉（已补 {rounds} 轮）"
                    )
                    break
            # 刹车二：轮间退避后再拉
            time.sleep(random.uniform(0.3, 0.5))
            body = self._fetch_body(subtitle_url, referer=referer, user_agent=LEGACY_UA)
            rounds += 1
            new_count = 0
            for seg in build_segments(body):
                key = (round(seg.start, 2), seg.text)
                if key not in merged:
                    merged[key] = seg
                    new_count += 1
            # 刹车三：本轮无新增 → 停
            if stop_on_no_new and new_count == 0:
                break
        return [merged[key] for key in sorted(merged.keys(), key=lambda item: item[0])], rounds

    def _fetch_body(self, subtitle_url: str, referer: Optional[str] = None, user_agent: Optional[str] = None) -> Any:
        try:
            resp = requests.get(
                self._normalize_url(subtitle_url),
                headers=self._headers(referer=referer, user_agent=user_agent),
                timeout=15,
            )
            if getattr(resp, "status_code", 200) != 200:
                logger.warning(f"下载字幕 JSON 失败：HTTP {resp.status_code}（{subtitle_url}）")
                return None
            return resp.json()
        except Exception as e:
            logger.warning(f"下载字幕 JSON 失败：{e}（{subtitle_url}）")
            return None

    def fetch_subtitles(self, video_url: str) -> Optional[TranscriptResult]:
        """兼容旧签名：只返回字幕本体，不返回元数据。"""
        result, _meta = self.fetch_subtitles_ex(video_url)
        return result

    def fetch_subtitles_ex(
        self,
        video_url: str,
        *,
        max_rounds: int = DEFAULT_MAX_ROUNDS,
        tail_margin_s: float = DEFAULT_TAIL_MARGIN_S,
        stop_on_no_new: bool = True,
        duration: Optional[float] = None,
    ) -> Tuple[Optional[TranscriptResult], Dict[str, Any]]:
        """FR-20 平台适配器入口：返回 (字幕结果, 元数据)。

        元数据字段：source / fallback / segments / rounds / elapsed_ms /
        reason_code / duration / player_api，供 subtitle_engine 汇总透出。
        """
        started = time.monotonic()
        self._clear_reason()
        self.need_login_subtitle = False
        self.last_track_type = ""
        self._player_api = ""
        self.last_duration = None

        def _meta(**extra: Any) -> Dict[str, Any]:
            meta = {
                "fallback": "legacy_player" if self._player_api == "legacy" else "none",
                "rounds": 0,
                "elapsed_ms": int((time.monotonic() - started) * 1000),
                "reason_code": self.last_reason_code,
                "duration": duration if duration is not None else self.last_duration,
                "player_api": self._player_api,
            }
            meta.update(extra)
            return meta

        # 统一 resolve 短链，避免 extract_video_id 和 extract_bilibili_p_number 各 resolve 一次
        if "b23.tv" in video_url:
            video_url = resolve_bilibili_short_url(video_url) or video_url

        bvid = extract_video_id(video_url, "bilibili")
        if not bvid:
            self._fail("no_bvid", f"无法从 URL 提取 B 站 BV 号：{video_url}")
            return None, _meta()

        p = extract_bilibili_p_number(video_url)

        cid = self._get_cid(bvid, p)
        if not cid:
            self._fail("no_cid", f"没有取到 cid（bvid={bvid}, p={p}），无法查询字幕")
            return None, _meta()

        # 调用方未显式传时长时，用 view 接口带回的时长
        if duration is None:
            duration = self.last_duration

        if not self._has_login_cookie():
            logger.info(f"未配置 B 站 Cookie，尝试匿名请求字幕（bvid={bvid}）；多数视频会返回空列表")

        subtitles = self._list_subtitles(bvid, cid)
        if not subtitles:
            # _list_subtitles 已经写清具体原因
            return None, _meta()

        track = self._pick(subtitles)
        if not track:
            self._fail("no_subtitle", f"字幕轨列表为空（bvid={bvid}, cid={cid}）")
            return None, _meta()

        subtitle_url = self._track_url(track)
        if not subtitle_url:
            self._fail(
                "subtitle_url_missing",
                f"字幕轨存在但没有 subtitle_url（bvid={bvid}, cid={cid}, "
                f"lan={track.get('lan')}）；通常是登录态/权限不足，接口未下发地址",
            )
            return None, _meta()

        lan = track.get("lan") or "zh"
        self.last_track_type = "ai" if self.is_ai_track(track) else "manual"
        referer = f"https://www.bilibili.com/video/{bvid}/"
        body = self._fetch_body(subtitle_url, referer=referer, user_agent=LEGACY_UA)
        segments = build_segments(body)
        refill_rounds = 0
        # AI 字幕 JSON 可能分批下发：按刹车规则补拉合并（人工字幕一次拿全，不补拉）
        if self.is_ai_track(track) and segments:
            segments, refill_rounds = self._refine_ai_segments(
                segments,
                subtitle_url,
                referer,
                max_rounds=max_rounds,
                tail_margin_s=tail_margin_s,
                stop_on_no_new=stop_on_no_new,
                duration=duration,
            )
        if not segments:
            self._fail(
                "subtitle_body_empty",
                f"字幕 JSON 已下载但解析不出内容（bvid={bvid}, cid={cid}, lan={lan}, "
                f"url={subtitle_url}）；可能是接口结构变更或地址已过期",
            )
            return None, _meta(rounds=refill_rounds)

        full_text = " ".join(s.text for s in segments)
        source = "bilibili_ai" if self.last_track_type == "ai" else "bilibili_manual"
        logger.info(
            f"B站直拉字幕成功: bvid={bvid} p={p} lan={lan} "
            f"type={self.last_track_type} api={self._player_api} 共 {len(segments)} 段（补拉 {refill_rounds} 轮）"
        )
        result = TranscriptResult(
            language=lan,
            full_text=full_text,
            segments=segments,
            raw={
                "source": "bilibili_player_api",
                "player_api": self._player_api,
                "bvid": bvid,
                "cid": cid,
                "p": p,
                "lan": lan,
                "track_type": self.last_track_type,
                "ai_type": track.get("ai_type"),
                "need_login_subtitle": self.need_login_subtitle,
                "refill_rounds": refill_rounds,
            },
        )
        meta = _meta(
            source=source,
            segments=len(segments),
            rounds=refill_rounds,
            elapsed_ms=int((time.monotonic() - started) * 1000),
            reason_code="",
        )
        return result, meta
