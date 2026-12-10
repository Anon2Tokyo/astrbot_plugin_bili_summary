"""Bilibili video metadata, DASH audio stream, and videoshot sprite sheet fetcher."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import re
import time
import urllib.parse
from dataclasses import dataclass, field
from typing import Any

import httpx
from PIL import Image

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

# Official Bilibili WBI mixin key permutation table
MIXIN_KEY_ENC_TAB = [
    46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35,
    27, 43, 5, 49, 33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13,
    37, 48, 7, 16, 24, 55, 40, 61, 26, 17, 0, 1, 60, 51, 30, 4,
    22, 25, 54, 21, 56, 59, 6, 63, 57, 62, 11, 36, 20, 34, 44, 52,
]

BV_PATTERN = re.compile(r"(BV1[0-9A-Za-z]{9})")
AV_PATTERN = re.compile(r"(?:^|[^0-9A-Za-z])av(\d+)", re.IGNORECASE)
SHORT_URL_PATTERN = re.compile(r"https?://(?:b23\.tv|bili2233\.cn)/[0-9A-Za-z_-]+")
PAGE_PARAM_PATTERN = re.compile(r"[?&]p=(\d+)", re.IGNORECASE)


@dataclass
class BiliTarget:
    """Parsed Bilibili video target."""

    bvid: str = ""
    aid: int | None = None
    page: int = 1
    short_url: str = ""


@dataclass
class KeyframeSample:
    """A single cropped keyframe extracted from Bilibili videoshot sprite sheets."""

    timestamp_sec: int
    timestamp_str: str
    jpeg_bytes: bytes


@dataclass
class BiliVideoInfo:
    """Normalized Bilibili video metadata."""

    bvid: str
    aid: int
    cid: int
    page: int
    total_pages: int
    title: str
    part_title: str
    owner_name: str
    owner_face: str
    cover_url: str
    desc: str
    duration_sec: int
    view_count: int = 0
    like_count: int = 0
    coin_count: int = 0
    favorite_count: int = 0

    @property
    def url(self) -> str:
        base = f"https://www.bilibili.com/video/{self.bvid}"
        return f"{base}?p={self.page}" if self.page > 1 else base

    @property
    def duration_str(self) -> str:
        return format_seconds(self.duration_sec)


@dataclass
class BiliMediaBundle:
    """All fetched media assets ready for Gemini multimodal summarization."""

    info: BiliVideoInfo
    audio_bytes: bytes
    audio_mime_type: str = "audio/mp4"
    keyframes: list[KeyframeSample] = field(default_factory=list)
    cover_data_uri: str = ""


def format_seconds(seconds: int) -> str:
    """Format seconds into MM:SS or HH:MM:SS."""
    seconds = max(0, int(seconds))
    hours, rem = divmod(seconds, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def extract_bili_target(text: str) -> BiliTarget | None:
    """Extract BV id, AV id, or b23.tv short URL from arbitrary message text."""
    if not text:
        return None

    # Unescape common JSON-escaped slashes from QQ/WeChat mini-program cards
    cleaned = text.replace("\\/", "/")

    page = 1
    page_match = PAGE_PARAM_PATTERN.search(cleaned)
    if page_match:
        page = max(1, int(page_match.group(1)))

    bv_match = BV_PATTERN.search(cleaned)
    if bv_match:
        return BiliTarget(bvid=bv_match.group(1), page=page)

    short_match = SHORT_URL_PATTERN.search(cleaned)
    if short_match:
        return BiliTarget(short_url=short_match.group(0), page=page)

    av_match = AV_PATTERN.search(cleaned)
    if av_match:
        return BiliTarget(aid=int(av_match.group(1)), page=page)

    return None


def compute_mixin_key(img_key: str, sub_key: str) -> str:
    """Derive 32-character WBI mixin key from img_key and sub_key."""
    raw = img_key + sub_key
    return "".join(raw[i] for i in MIXIN_KEY_ENC_TAB)[:32]


def sign_wbi_params(
    params: dict[str, Any], img_key: str, sub_key: str, wts: int | None = None
) -> dict[str, Any]:
    """Sign query parameters using Bilibili WBI algorithm."""
    mixin_key = compute_mixin_key(img_key, sub_key)
    signed = dict(params)
    signed["wts"] = int(time.time()) if wts is None else wts
    signed = dict(sorted(signed.items()))

    # Filter forbidden characters per Bilibili WBI spec
    filtered = {
        k: "".join(ch for ch in str(v) if ch not in "!'()*")
        for k, v in signed.items()
    }
    query = urllib.parse.urlencode(filtered)
    signed["w_rid"] = hashlib.md5((query + mixin_key).encode("utf-8")).hexdigest()
    return signed


def compute_dynamic_keyframe_count(duration_sec: int, max_keyframes: int) -> int:
    """Choose an efficient keyframe count scaled by video duration, capped by max_keyframes."""
    if max_keyframes <= 0:
        return 0
    if duration_sec <= 90:
        target = 4
    elif duration_sec <= 300:
        target = 6
    elif duration_sec <= 900:
        target = 10
    else:
        target = max_keyframes
    return min(max_keyframes, target)


def select_sample_indices(total_frames: int, target_count: int) -> list[int]:
    """Select evenly distributed frame indices across the timeline."""
    if total_frames <= 0 or target_count <= 0:
        return []
    if total_frames <= target_count:
        return list(range(total_frames))
    if target_count == 1:
        return [total_frames // 2]

    # Sample evenly from near start to near end to avoid pure black intro/outro frames
    step = (total_frames - 1) / (target_count - 1)
    indices: list[int] = []
    seen: set[int] = set()
    for i in range(target_count):
        idx = min(total_frames - 1, max(0, round(i * step)))
        if idx not in seen:
            seen.add(idx)
            indices.append(idx)
    return indices


def crop_sprite_frame(
    sheet_image: Image.Image,
    local_index: int,
    x_len: int,
    y_len: int,
    x_size: int,
    y_size: int,
) -> bytes:
    """Crop a single cell from a Bilibili videoshot sprite sheet into JPEG bytes."""
    row = local_index // x_len
    col = local_index % x_len
    if row >= y_len:
        raise ValueError(f"Frame index {local_index} exceeds grid {x_len}x{y_len}")

    left = col * x_size
    top = row * y_size
    right = min(sheet_image.width, left + x_size)
    bottom = min(sheet_image.height, top + y_size)

    tile = sheet_image.crop((left, top, right, bottom)).convert("RGB")
    buf = io.BytesIO()
    tile.save(buf, format="JPEG", quality=85)
    return buf.getvalue()


class BilibiliClient:
    """Async client for fetching Bilibili video info, DASH audio, and videoshot keyframes."""

    def __init__(
        self,
        sessdata: str = "",
        proxy: str = "",
        timeout: float = 30.0,
    ) -> None:
        self.sessdata = sessdata.strip()
        self.proxy = proxy.strip() or None
        self.timeout = timeout
        self._wbi_keys: tuple[str, str] | None = None
        self._wbi_fetched_at: float = 0.0
        self._preferred_audio_host: str = ""
        self._shared_client: httpx.AsyncClient | None = None

    def _build_headers(self) -> dict[str, str]:
        headers = {
            "User-Agent": DEFAULT_USER_AGENT,
            "Referer": "https://www.bilibili.com/",
            "Origin": "https://www.bilibili.com",
        }
        if self.sessdata:
            headers["Cookie"] = f"SESSDATA={self.sessdata}"
        return headers

    def _get_client(self) -> httpx.AsyncClient:
        """Return a warm, reusable AsyncClient with connection pooling."""
        if self._shared_client is None or self._shared_client.is_closed:
            self._shared_client = httpx.AsyncClient(
                headers=self._build_headers(),
                proxy=self.proxy,
                timeout=httpx.Timeout(self.timeout, connect=10.0),
                follow_redirects=True,
                limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
            )
        return self._shared_client

    async def aclose(self) -> None:
        """Close the shared HTTP connection pool."""
        if self._shared_client is not None and not self._shared_client.is_closed:
            await self._shared_client.aclose()
            self._shared_client = None

    async def resolve_target(self, text: str) -> BiliTarget:
        """Parse text and resolve short URLs (b23.tv) to a concrete BV/AV target."""
        target = extract_bili_target(text)
        if not target:
            raise ValueError("未在消息中识别到有效的 B 站链接或 BV 号。")

        if target.short_url and not target.bvid and target.aid is None:
            client = self._get_client()
            resp = await client.get(target.short_url, timeout=15.0)
            final_url = str(resp.url)
            resolved = extract_bili_target(final_url)
            if not resolved or (not resolved.bvid and resolved.aid is None):
                raise ValueError(f"短链解析失败，未找到视频 BV 号：{final_url}")
            if target.page > 1 and resolved.page == 1:
                resolved.page = target.page
            return resolved

        return target

    async def _get_wbi_keys(self, client: httpx.AsyncClient) -> tuple[str, str]:
        now = time.time()
        if self._wbi_keys and (now - self._wbi_fetched_at < 3600):
            return self._wbi_keys

        resp = await client.get("https://api.bilibili.com/x/web-interface/nav", timeout=15.0)
        resp.raise_for_status()
        payload = resp.json()
        wbi_img = payload.get("data", {}).get("wbi_img", {})
        img_url = wbi_img.get("img_url", "")
        sub_url = wbi_img.get("sub_url", "")
        if not img_url or not sub_url:
            raise RuntimeError("无法获取 B 站 WBI 签名密钥。")

        img_key = img_url.rsplit("/", 1)[-1].split(".")[0]
        sub_key = sub_url.rsplit("/", 1)[-1].split(".")[0]
        self._wbi_keys = (img_key, sub_key)
        self._wbi_fetched_at = now
        return self._wbi_keys

    async def fetch_video_info(self, target: BiliTarget) -> BiliVideoInfo:
        """Fetch video metadata and resolve the target page's cid and duration."""
        params: dict[str, Any] = {}
        if target.bvid:
            params["bvid"] = target.bvid
        elif target.aid is not None:
            params["aid"] = target.aid
        else:
            raise ValueError("缺少 BV 号或 AV 号。")

        client = self._get_client()
        resp = await client.get(
            "https://api.bilibili.com/x/web-interface/view",
            params=params,
            timeout=15.0,
        )
        resp.raise_for_status()
        payload = resp.json()

        if payload.get("code") != 0:
            raise RuntimeError(
                f"获取 B 站视频信息失败 (code={payload.get('code')}): {payload.get('message')}"
            )

        data = payload["data"]
        pages = data.get("pages") or []
        total_pages = max(1, len(pages))
        page_idx = min(max(1, target.page), total_pages)
        page_info = pages[page_idx - 1] if pages else {}

        cid = int(page_info.get("cid") or data.get("cid") or 0)
        duration_sec = int(page_info.get("duration") or data.get("duration") or 0)
        part_title = str(page_info.get("part") or "").strip()

        owner = data.get("owner") or {}
        stat = data.get("stat") or {}
        cover_url = str(data.get("pic") or "").strip()
        if cover_url.startswith("http://"):
            cover_url = "https://" + cover_url[len("http://") :]

        return BiliVideoInfo(
            bvid=str(data["bvid"]),
            aid=int(data["aid"]),
            cid=cid,
            page=page_idx,
            total_pages=total_pages,
            title=str(data.get("title") or "").strip(),
            part_title=part_title,
            owner_name=str(owner.get("name") or "未知 UP 主").strip(),
            owner_face=str(owner.get("face") or "").strip(),
            cover_url=cover_url,
            desc=str(data.get("desc") or "").strip(),
            duration_sec=duration_sec,
            view_count=int(stat.get("view") or 0),
            like_count=int(stat.get("like") or 0),
            coin_count=int(stat.get("coin") or 0),
            favorite_count=int(stat.get("favorite") or 0),
        )

    async def fetch_audio_bytes(
        self,
        info: BiliVideoInfo,
        max_bytes: int = 45 * 1024 * 1024,
    ) -> tuple[bytes, str]:
        """Download the lowest-bitrate DASH audio stream (typically 30216 / 64kbps)."""
        client = self._get_client()
        img_key, sub_key = await self._get_wbi_keys(client)
        signed_params = sign_wbi_params(
            {
                "bvid": info.bvid,
                "cid": info.cid,
                "fnval": 16,
                "fnver": 0,
                "fourk": 1,
            },
            img_key,
            sub_key,
        )
        resp = await client.get(
            "https://api.bilibili.com/x/player/wbi/playurl",
            params=signed_params,
            timeout=15.0,
        )
        resp.raise_for_status()
        payload = resp.json()

        if payload.get("code") != 0:
            raise RuntimeError(
                f"获取视频音频流失败 (code={payload.get('code')}): {payload.get('message')}"
            )

        dash = payload.get("data", {}).get("dash") or {}
        audio_streams = dash.get("audio") or []
        if not audio_streams:
            raise RuntimeError("该视频未提供 DASH 纯音频流，可能是充电专属/番剧受限视频。")

        # Pick the smallest bandwidth audio stream (e.g., 30216 ~64kbps)
        audio_streams_sorted = sorted(
            audio_streams,
            key=lambda item: (
                int(item.get("bandwidth") or 10**9),
                int(item.get("id") or 10**9),
            ),
        )
        chosen = audio_streams_sorted[0]
        candidate_urls = [chosen.get("baseUrl") or chosen.get("base_url")]
        backup_urls = chosen.get("backupUrl") or chosen.get("backup_url") or []
        candidate_urls.extend(backup_urls)
        candidate_urls = [u for u in candidate_urls if u]

        # Prioritize last known working CDN mirror host, and append domestic
        # bilivideo mirror hosts as automatic fallbacks for overseas servers.
        if candidate_urls:
            parsed_primary = urllib.parse.urlparse(candidate_urls[0])
            fallback_hosts = (
                "upos-sz-mirrorcos.bilivideo.com",
                "upos-sz-mirrorali.bilivideo.com",
                "upos-sz-mirrorhw.bilivideo.com",
            )
            existing_hosts = {urllib.parse.urlparse(u).netloc for u in candidate_urls}
            for host in fallback_hosts:
                if host not in existing_hosts:
                    candidate_urls.append(
                        urllib.parse.urlunparse(parsed_primary._replace(netloc=host))
                    )
            if self._preferred_audio_host:
                preferred_url = urllib.parse.urlunparse(
                    parsed_primary._replace(netloc=self._preferred_audio_host)
                )
                candidate_urls = [
                    preferred_url,
                    *[
                        u
                        for u in candidate_urls
                        if urllib.parse.urlparse(u).netloc != self._preferred_audio_host
                    ],
                ]

        last_err: Exception | None = None
        for url in candidate_urls:
            try:
                chunks: list[bytes] = []
                total = 0
                async with client.stream("GET", url, timeout=60.0) as stream_resp:
                    stream_resp.raise_for_status()
                    async for chunk in stream_resp.aiter_bytes(chunk_size=65536):
                        total += len(chunk)
                        if total > max_bytes:
                            raise ValueError(
                                f"纯音频体积超过上限 ({max_bytes // (1024 * 1024)}MB)，已中止下载。"
                            )
                        chunks.append(chunk)
                audio_data = b"".join(chunks)
                if not audio_data:
                    raise RuntimeError("下载到的音频流为空。")
                self._preferred_audio_host = urllib.parse.urlparse(url).netloc
                mime_type = str(chosen.get("mimeType") or chosen.get("mime_type") or "audio/mp4")
                mime_type = mime_type.split(";")[0].strip() or "audio/mp4"
                return audio_data, mime_type
            except ValueError:
                raise
            except Exception as exc:
                last_err = exc

        raise RuntimeError(f"下载 B 站音频流失败：{last_err}")

    async def fetch_cover_data_uri(self, cover_url: str) -> str:
        """Pre-fetch a compact thumbnail of the video cover as a base64 data URI."""
        if not cover_url:
            return ""
        thumb_url = (
            f"{cover_url}@480w_300h_1c.jpg"
            if "@" not in cover_url and "hdslb.com" in cover_url
            else cover_url
        )
        try:
            client = self._get_client()
            resp = await client.get(thumb_url, timeout=10.0)
            resp.raise_for_status()
            if not resp.content:
                return ""
            ctype = resp.headers.get("content-type", "image/jpeg").split(";")[0].strip()
            encoded = base64.b64encode(resp.content).decode("ascii")
            return f"data:{ctype};base64,{encoded}"
        except Exception:
            return ""

    async def fetch_sprite_keyframes(
        self,
        info: BiliVideoInfo,
        keyframe_count: int = 12,
    ) -> list[KeyframeSample]:
        """Fetch Bilibili videoshot sprite sheets and crop evenly spaced keyframes."""
        if keyframe_count <= 0:
            return []

        client = self._get_client()
        resp = await client.get(
            "https://api.bilibili.com/x/player/videoshot",
            params={"bvid": info.bvid, "cid": info.cid, "index": 1},
            timeout=15.0,
        )
        resp.raise_for_status()
        payload = resp.json()

        if payload.get("code") != 0:
            return []

        data = payload.get("data") or {}
        images: list[str] = data.get("image") or []
        if not images:
            return []

        x_len = int(data.get("img_x_len") or 10)
        y_len = int(data.get("img_y_len") or 10)
        x_size = int(data.get("img_x_size") or 160)
        y_size = int(data.get("img_y_size") or 90)
        per_sheet = max(1, x_len * y_len)

        timestamps: list[int] = data.get("index") or []
        total_frames = len(timestamps) if timestamps else len(images) * per_sheet
        if total_frames <= 0:
            return []

        sample_indices = select_sample_indices(total_frames, keyframe_count)
        needed_sheets: dict[int, list[int]] = {}
        for global_idx in sample_indices:
            sheet_idx = global_idx // per_sheet
            if sheet_idx < len(images):
                needed_sheets.setdefault(sheet_idx, []).append(global_idx)

        samples: list[KeyframeSample] = []
        for sheet_idx, global_indices in sorted(needed_sheets.items()):
            raw_url = images[sheet_idx]
            sheet_url = f"https:{raw_url}" if raw_url.startswith("//") else raw_url
            img_resp = await client.get(sheet_url, timeout=15.0)
            img_resp.raise_for_status()

            with Image.open(io.BytesIO(img_resp.content)) as sheet_img:
                for global_idx in global_indices:
                    local_idx = global_idx % per_sheet
                    try:
                        jpeg_bytes = crop_sprite_frame(
                            sheet_img, local_idx, x_len, y_len, x_size, y_size
                        )
                    except ValueError:
                        continue

                    if global_idx < len(timestamps):
                        ts_sec = int(timestamps[global_idx])
                    else:
                        ratio = global_idx / max(1, total_frames - 1)
                        ts_sec = int(ratio * info.duration_sec)

                    samples.append(
                        KeyframeSample(
                            timestamp_sec=ts_sec,
                            timestamp_str=format_seconds(ts_sec),
                            jpeg_bytes=jpeg_bytes,
                        )
                    )

        samples.sort(key=lambda s: s.timestamp_sec)
        return samples

    async def fetch_media_bundle(
        self,
        info: BiliVideoInfo,
        keyframe_count: int = 12,
        max_audio_bytes: int = 45 * 1024 * 1024,
    ) -> BiliMediaBundle:
        """Fetch audio, videoshot keyframes, and cover thumbnail concurrently."""
        effective_keyframes = compute_dynamic_keyframe_count(
            info.duration_sec, keyframe_count
        )

        audio_task = asyncio.create_task(
            self.fetch_audio_bytes(info, max_bytes=max_audio_bytes)
        )
        frames_task = asyncio.create_task(
            self.fetch_sprite_keyframes(info, keyframe_count=effective_keyframes)
        )
        cover_task = asyncio.create_task(self.fetch_cover_data_uri(info.cover_url))

        audio_bytes, audio_mime = await audio_task
        try:
            keyframes = await frames_task
        except Exception:
            keyframes = []
        try:
            cover_data_uri = await cover_task
        except Exception:
            cover_data_uri = ""

        return BiliMediaBundle(
            info=info,
            audio_bytes=audio_bytes,
            audio_mime_type=audio_mime,
            keyframes=keyframes,
            cover_data_uri=cover_data_uri,
        )
