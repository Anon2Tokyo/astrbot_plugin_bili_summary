"""AstrBot plugin: Bilibili video multimodal summarizer (audio + sprite keyframes -> Gemini)."""

from __future__ import annotations

import asyncio
import os
import sys
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any

from astrbot.api import logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star, register

_PLUGIN_DIR = os.path.dirname(os.path.abspath(__file__))
if _PLUGIN_DIR not in sys.path:
    sys.path.insert(0, _PLUGIN_DIR)

from bilibili_client import BilibiliClient, extract_bili_target  # noqa: E402
from cache_store import SummaryCacheStore  # noqa: E402
from card_renderer import (  # noqa: E402
    SUMMARY_CARD_TEMPLATE,
    build_card_data,
    format_plain_text_summary,
)
from gemini_summarizer import GeminiSummarizer  # noqa: E402


def _extract_text_from_message_components(components: Any) -> str:
    """Extract searchable text (plain text, reply chains, JSON/XML cards, shares) from message components."""
    if not components:
        return ""

    parts: list[str] = []
    for comp in components:
        comp_type = type(comp).__name__
        if comp_type == "Reply":
            reply_text = getattr(comp, "message_str", "") or ""
            if reply_text:
                parts.append(str(reply_text))
            reply_chain = getattr(comp, "chain", None)
            if reply_chain:
                parts.append(_extract_text_from_message_components(reply_chain))
            continue

        for attr in ("text", "data", "url", "content", "title"):
            val = getattr(comp, attr, None)
            if val is not None:
                parts.append(str(val))

    return "\n".join(p for p in parts if p)


@register(
    "astrbot_plugin_bili_summary",
    "soyorin",
    "B 站视频多模态总结插件：拉取低码率纯音频 + 雪碧图关键帧，调用 Gemini 生成高颜值图片总结卡片",
    "v1.0.0",
    "https://github.com/Anon2Tokyo/astrbot_plugin_bili_summary",
)
class BiliSummaryPlugin(Star):
    """AstrBot plugin for summarizing Bilibili videos via Gemini multimodal models."""

    def __init__(self, context: Context, config: dict[str, Any] | None = None) -> None:
        super().__init__(context)
        self.config: dict[str, Any] = config or {}
        cache_path = Path(_PLUGIN_DIR) / "data" / "summary_cache.db"
        self.cache = SummaryCacheStore(cache_path)
        self._bili_client: BilibiliClient | None = None
        self._bili_cfg_sig: tuple[str, str] | None = None
        self._summarizer: GeminiSummarizer | None = None
        self._summarizer_cfg_sig: tuple[Any, ...] | None = None

    def _get_bili_client(self) -> BilibiliClient:
        sessdata = str(self.config.get("sessdata", ""))
        bili_proxy = str(self.config.get("bili_proxy", ""))
        sig = (sessdata, bili_proxy)
        if self._bili_client is None or self._bili_cfg_sig != sig:
            self._bili_client = BilibiliClient(sessdata=sessdata, proxy=bili_proxy)
            self._bili_cfg_sig = sig
        return self._bili_client

    def _get_summarizer(self) -> GeminiSummarizer:
        api_key = str(self.config.get("gemini_api_key", ""))
        model = str(self.config.get("gemini_model", "gemini-3.8-flash"))
        base_url = str(self.config.get("gemini_base_url", ""))
        proxy = str(self.config.get("gemini_proxy", ""))
        use_vertexai = bool(self.config.get("use_vertexai", False))
        vertex_project = str(self.config.get("vertex_project", ""))
        vertex_location = str(self.config.get("vertex_location", "global"))
        sig = (api_key, model, base_url, proxy, use_vertexai, vertex_project, vertex_location)
        if self._summarizer is None or self._summarizer_cfg_sig != sig:
            self._summarizer = GeminiSummarizer(
                api_key=api_key,
                model=model,
                base_url=base_url,
                proxy=proxy,
                use_vertexai=use_vertexai,
                vertex_project=vertex_project,
                vertex_location=vertex_location,
            )
            self._summarizer_cfg_sig = sig
        return self._summarizer

    async def terminate(self) -> None:
        """Close persistent HTTP client pools on plugin unload."""
        if self._bili_client is not None:
            await self._bili_client.aclose()

    def _collect_candidate_text(self, event: AstrMessageEvent, raw_args: str) -> str:
        """Combine command arguments and replied message content to locate a Bilibili link."""
        candidates: list[str] = []
        if raw_args.strip():
            candidates.append(raw_args.strip())

        msg_obj = getattr(event, "message_obj", None)
        msg_components = getattr(msg_obj, "message", None) if msg_obj else None
        if msg_components:
            extracted = _extract_text_from_message_components(msg_components)
            if extracted:
                candidates.append(extracted)

        return "\n".join(candidates)

    @filter.command("bsum", alias={"busm"})
    async def summarize_bilibili(self, event: AstrMessageEvent, url_or_bvid: str = ""):
        """总结 B 站视频内容。用法：/bsum <B站链接或BV号>（也支持 /busm 或引用含链接的消息直接发送 /bsum）。"""
        raw_input = (url_or_bvid or "").strip()
        force_refresh = False

        # Support optional -f / --force flag to bypass cache
        tokens = raw_input.split()
        filtered_tokens: list[str] = []
        for token in tokens:
            if token in ("-f", "--force"):
                force_refresh = True
            else:
                filtered_tokens.append(token)
        cleaned_args = " ".join(filtered_tokens)

        candidate_text = self._collect_candidate_text(event, cleaned_args)
        if not extract_bili_target(candidate_text):
            yield event.plain_result(
                "请提供 B 站视频链接或 BV 号，例如：\n"
                "• /bsum https://www.bilibili.com/video/BV1xx411c7mD\n"
                "• /busm BV1xx411c7mD\n"
                "• 或直接引用群友发的 B 站链接/小程序卡片后发送 /bsum"
            )
            return

        use_vertexai = bool(self.config.get("use_vertexai", False))
        api_key = str(self.config.get("gemini_api_key", "")).strip()
        vertex_project = str(self.config.get("vertex_project", "")).strip()
        if not use_vertexai and not api_key:
            yield event.plain_result(
                "尚未配置 Gemini API Key，请先在 AstrBot 管理面板的插件配置中填写 gemini_api_key（或开启 use_vertexai 并配置 vertex_project）。"
            )
            return
        if use_vertexai and not vertex_project and not api_key:
            yield event.plain_result(
                "已开启 Vertex AI 模式，请填写 vertex_project（配合本机 GCP ADC 凭据）或 gemini_api_key。"
            )
            return

        start_ts = time.perf_counter()
        bili_client = self._get_bili_client()
        summarizer = self._get_summarizer()
        ttl_hours = float(self.config.get("cache_ttl_hours", 24))
        max_minutes = int(self.config.get("max_duration_minutes", 30))
        keyframe_count = int(self.config.get("keyframe_count", 12))
        render_card = bool(self.config.get("render_image_card", True))

        try:
            target = await bili_client.resolve_target(candidate_text)
            info = await bili_client.fetch_video_info(target)
        except Exception as exc:
            logger.warning(f"[BiliSummary] 解析视频信息失败: {exc}")
            yield event.plain_result(f"解析 B 站视频失败：{exc}")
            return

        cached = None if force_refresh else self.cache.get(info.bvid, info.page, ttl_hours)
        if cached:
            elapsed = time.perf_counter() - start_ts
            card_data = build_card_data(
                cached["video_info"],
                cached["summary"],
                elapsed_sec=elapsed,
                total_tokens=0,
                from_cache=True,
            )
            async for res in self._send_summary_result(event, card_data, render_card):
                yield res
            return

        if max_minutes > 0 and info.duration_sec > max_minutes * 60:
            yield event.plain_result(
                f"视频《{info.title}》时长为 {info.duration_str}，"
                f"已超过当前配置的最大解析上限（{max_minutes} 分钟）。"
            )
            return

        yield event.plain_result(
            f"🔍 正在解析《{info.title}》({info.duration_str})，请稍候..."
        )

        try:
            bundle = await bili_client.fetch_media_bundle(
                info,
                keyframe_count=keyframe_count,
            )
            summary_output = await summarizer.summarize_with_usage(bundle)
        except Exception as exc:
            logger.error(f"[BiliSummary] 视频总结失败 ({info.bvid}): {exc}")
            yield event.plain_result(f"视频总结失败：{exc}")
            return

        video_info_dict = asdict(info)
        video_info_dict["duration_str"] = info.duration_str
        cover_url = video_info_dict.get("cover_url", "")
        if cover_url and "@" not in cover_url and "hdslb.com" in cover_url:
            video_info_dict["cover_url"] = f"{cover_url}@480w_300h_1c.jpg"
        summary_dict = summary_output.summary.model_dump()

        if ttl_hours > 0:
            self.cache.set(
                info.bvid,
                info.page,
                {
                    "video_info": video_info_dict,
                    "summary": summary_dict,
                    "total_tokens": summary_output.total_tokens,
                },
            )

        elapsed = time.perf_counter() - start_ts
        card_data = build_card_data(
            video_info_dict,
            summary_dict,
            elapsed_sec=elapsed,
            total_tokens=summary_output.total_tokens,
            from_cache=False,
        )

        async for res in self._send_summary_result(event, card_data, render_card):
            yield res

    async def _send_summary_result(
        self,
        event: AstrMessageEvent,
        card_data: dict[str, Any],
        render_card: bool,
    ):
        """Render and yield the image card, falling back cleanly to plain text on error."""
        if render_card:
            try:
                img_path = await asyncio.wait_for(
                    self.html_render(
                        SUMMARY_CARD_TEMPLATE,
                        card_data,
                        return_url=False,
                        options={"full_page": True, "type": "png"},
                        umo=event.unified_msg_origin,
                    ),
                    timeout=25.0,
                )
                yield event.image_result(img_path)
                return
            except Exception as exc:
                logger.warning(f"[BiliSummary] 图片卡片渲染失败或超时，已自动降级为纯文本: {exc}")

        yield event.plain_result(format_plain_text_summary(card_data))
