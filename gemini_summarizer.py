"""Gemini multimodal video summarizer using audio + sprite-sheet keyframes."""

from __future__ import annotations

from dataclasses import dataclass
import asyncio
import os
import tempfile
from typing import Any

from google import genai
from google.genai import types
from pydantic import BaseModel, Field

from bilibili_client import BiliMediaBundle


class TimelineItem(BaseModel):
    """A single section entry in the video timeline summary."""

    timestamp: str = Field(description="起始时间，如 00:45")
    title: str = Field(description="精炼小标题，4~10字")
    detail: str = Field(description="核心内容概括，15~35字")


class VideoSummary(BaseModel):
    """Structured JSON output schema returned by Gemini."""

    one_sentence_summary: str = Field(
        description="一句话省流总结，直击核心结论或最大看点，25~55字"
    )
    category: str = Field(
        description="内容类型标签，如：硬核科普、数码评测、实战教程、资讯解读、生活杂谈、整活娱乐"
    )
    highlights: list[str] = Field(
        description="2~4 条核心干货或看点，每条 12~35字"
    )
    timeline: list[TimelineItem] = Field(
        description="按时间顺序排列的 2~5 个核心分段时间轴"
    )
    has_sponsor: bool = Field(
        description="是否包含明显恰饭、软广、硬广或带货推广"
    )
    sponsor_note: str = Field(
        description="若有推广则简述时间段与产品；若无则写“未发现明显推广/恰饭内容，可安心观看。”"
    )
    worth_watching_score: int = Field(
        ge=1,
        le=10,
        description="1~10 分推荐观看指数",
    )
    worth_watching_reason: str = Field(
        description="一句话推荐或省流理由，12~30字"
    )
    tags: list[str] = Field(
        description="3~4 个简洁关键词标签（不带 # 号）"
    )


@dataclass
class SummaryOutput:
    """Summary payload paired with token usage metrics."""

    summary: VideoSummary
    prompt_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0


SYSTEM_PROMPT = """你是一名专业、客观、毒舌但不失温度的 B 站视频内容总结助手。
你会同时收到一条 B 站视频的：
1. 基础元数据（标题、UP主、简介、时长）
2. 完整纯音频轨（包含 UP 主的全部口播与声音信息）
3. 按时间顺序排列的画面关键帧截图（每张图前都标有精确时间戳）

请综合“听到的口播内容”和“看到的画面信息（如 PPT、字幕、参数表、实物展示、画面切换）”，输出高度凝练、准确、接地气的中文结构化总结：
- 忠实于视频实际内容，严禁编造未提及的事实或参数；
- 准确识别并纠正专有名词（可结合标题、简介与画面文字）；
- 若视频中插入了恰饭/商单/口播推广，务必在 has_sponsor 与 sponsor_note 中如实标注时间段与产品；
- 语言简洁利落，适合群聊快速阅读（省流党友好）。"""


INLINE_AUDIO_LIMIT_BYTES = 15 * 1024 * 1024


class GeminiSummarizer:
    """Multimodal video summarizer backed by the Google GenAI Python SDK (API Key or Vertex AI)."""

    def __init__(
        self,
        api_key: str = "",
        model: str = "gemini-3.8-flash",
        base_url: str = "",
        proxy: str = "",
        use_vertexai: bool = False,
        vertex_project: str = "",
        vertex_location: str = "global",
        timeout: float = 120.0,
    ) -> None:
        self.api_key = api_key.strip()
        self.model = model.strip() or "gemini-3.8-flash"
        self.base_url = base_url.strip()
        self.proxy = proxy.strip()
        self.use_vertexai = use_vertexai
        self.vertex_project = vertex_project.strip()
        self.vertex_location = vertex_location.strip() or "global"
        self.timeout = timeout
        self._client: genai.Client | None = None

    def _build_client(self) -> genai.Client:
        if self._client is not None:
            return self._client

        http_options_kwargs: dict[str, Any] = {
            "timeout": int(self.timeout * 1000),
        }
        if self.base_url:
            http_options_kwargs["base_url"] = self.base_url
        if self.proxy:
            http_options_kwargs["client_args"] = {"proxy": self.proxy}
            http_options_kwargs["async_client_args"] = {"proxy": self.proxy}

        http_options = types.HttpOptions(**http_options_kwargs)

        if self.use_vertexai:
            if self.vertex_project:
                self._client = genai.Client(
                    vertexai=True,
                    project=self.vertex_project,
                    location=self.vertex_location,
                    http_options=http_options,
                )
                return self._client
            if self.api_key:
                self._client = genai.Client(
                    vertexai=True,
                    api_key=self.api_key,
                    http_options=http_options,
                )
                return self._client
            raise ValueError(
                "已开启 Vertex AI 模式，请填写 vertex_project（使用本地 ADC 凭据）或 gemini_api_key。"
            )

        if not self.api_key:
            raise ValueError("尚未配置 Gemini API Key (gemini_api_key)。")

        self._client = genai.Client(
            api_key=self.api_key,
            http_options=http_options,
        )
        return self._client

    def _build_metadata_prompt(self, bundle: BiliMediaBundle) -> str:
        info = bundle.info
        lines = [
            "【视频基础元数据】",
            f"- 标题：{info.title}",
        ]
        if info.total_pages > 1 and info.part_title:
            lines.append(f"- 当前分P：P{info.page}/{info.total_pages} {info.part_title}")
        lines.extend(
            [
                f"- UP主：{info.owner_name}",
                f"- 时长：{info.duration_str}（{info.duration_sec} 秒）",
                f"- BV号：{info.bvid}",
            ]
        )
        if info.desc:
            desc_short = info.desc[:500] + ("..." if len(info.desc) > 500 else "")
            lines.append(f"- 简介：{desc_short}")

        if bundle.keyframes:
            lines.append(
                f"\n接下来将依次附上完整音频轨，以及 {len(bundle.keyframes)} 张按时间顺序排列的画面关键帧。"
            )
        else:
            lines.append(
                "\n（注：该视频暂未生成雪碧图关键帧，请直接基于完整音频轨与元数据完成总结。）"
            )
        lines.append("请严格按照 JSON Schema 输出结构化视频总结。")
        return "\n".join(lines)

    def _summarize_sync(self, bundle: BiliMediaBundle) -> VideoSummary:
        client = self._build_client()
        uploaded_file: Any = None
        tmp_path: str | None = None

        try:
            contents: list[Any] = [self._build_metadata_prompt(bundle)]

            if self.use_vertexai or len(bundle.audio_bytes) <= INLINE_AUDIO_LIMIT_BYTES:
                contents.append(
                    types.Part.from_bytes(
                        data=bundle.audio_bytes,
                        mime_type=bundle.audio_mime_type,
                    )
                )
            else:
                fd, tmp_path = tempfile.mkstemp(suffix=".m4a", prefix="bili_audio_")
                with os.fdopen(fd, "wb") as f:
                    f.write(bundle.audio_bytes)
                uploaded_file = client.files.upload(
                    file=tmp_path,
                    config={"mime_type": bundle.audio_mime_type},
                )
                contents.append(uploaded_file)

            for frame in bundle.keyframes:
                contents.append(f"[画面关键帧 {frame.timestamp_str}]")
                contents.append(
                    types.Part.from_bytes(
                        data=frame.jpeg_bytes,
                        mime_type="image/jpeg",
                    )
                )

            config_kwargs: dict[str, Any] = {
                "system_instruction": SYSTEM_PROMPT,
                "response_mime_type": "application/json",
                "response_schema": VideoSummary,
                "temperature": 0.3,
                "media_resolution": types.MediaResolution.MEDIA_RESOLUTION_LOW,
                "thinking_config": types.ThinkingConfig(thinking_level="low"),
            }

            try:
                response = client.models.generate_content(
                    model=self.model,
                    contents=contents,
                    config=types.GenerateContentConfig(**config_kwargs),
                )
            except Exception as exc:
                # Gracefully fall back if a custom/older model rejects thinking_level or media_resolution
                err_msg = str(exc).lower()
                if "thinking" in err_msg or "media_resolution" in err_msg:
                    config_kwargs.pop("thinking_config", None)
                    config_kwargs.pop("media_resolution", None)
                    response = client.models.generate_content(
                        model=self.model,
                        contents=contents,
                        config=types.GenerateContentConfig(**config_kwargs),
                    )
                else:
                    raise

            usage = getattr(response, "usage_metadata", None)
            prompt_tokens = int(getattr(usage, "prompt_token_count", 0) or 0)
            output_tokens = int(getattr(usage, "candidates_token_count", 0) or 0)
            total_tokens = int(
                getattr(usage, "total_token_count", 0) or (prompt_tokens + output_tokens)
            )

            if getattr(response, "parsed", None) is not None and isinstance(
                response.parsed, VideoSummary
            ):
                parsed_summary = response.parsed
            else:
                raw_text = (response.text or "").strip()
                if not raw_text:
                    raise RuntimeError("Gemini 返回了空响应，未能生成视频总结。")
                parsed_summary = VideoSummary.model_validate_json(raw_text)

            return SummaryOutput(
                summary=parsed_summary,
                prompt_tokens=prompt_tokens,
                output_tokens=output_tokens,
                total_tokens=total_tokens,
            )
        finally:
            if uploaded_file is not None:
                try:
                    client.files.delete(name=uploaded_file.name)
                except Exception:
                    pass
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass

    async def summarize_with_usage(self, bundle: BiliMediaBundle) -> SummaryOutput:
        """Run multimodal summarization and return both summary and token usage."""
        return await asyncio.to_thread(self._summarize_sync, bundle)

    async def summarize(self, bundle: BiliMediaBundle) -> VideoSummary:
        """Run multimodal summarization without blocking the asyncio event loop."""
        result = await self.summarize_with_usage(bundle)
        return result.summary
