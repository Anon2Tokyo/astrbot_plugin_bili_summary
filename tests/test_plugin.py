"""Unit tests for astrbot_plugin_bili_summary core modules."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

PLUGIN_DIR = Path(__file__).resolve().parent.parent
if str(PLUGIN_DIR) not in sys.path:
    sys.path.insert(0, str(PLUGIN_DIR))

from bilibili_client import (  # noqa: E402
    compute_dynamic_keyframe_count,
    compute_mixin_key,
    crop_sprite_frame,
    extract_bili_target,
    format_seconds,
    select_sample_indices,
    sign_wbi_params,
)
from cache_store import SummaryCacheStore  # noqa: E402
from card_renderer import (  # noqa: E402
    SUMMARY_CARD_TEMPLATE,
    build_card_data,
    format_plain_text_summary,
)


class TestBilibiliClientHelpers(unittest.TestCase):
    def test_extract_bv_with_page(self) -> None:
        target = extract_bili_target("看看这个 https://www.bilibili.com/video/BV1xx411c7mD?p=3&vd_source=abc")
        self.assertIsNotNone(target)
        assert target is not None
        self.assertEqual(target.bvid, "BV1xx411c7mD")
        self.assertEqual(target.page, 3)

    def test_extract_short_url_from_escaped_json_card(self) -> None:
        card_json = '{"meta":{"detail_1":{"qqdocurl":"https:\\/\\/b23.tv\\/AbCdEf1"}}}'
        target = extract_bili_target(card_json)
        self.assertIsNotNone(target)
        assert target is not None
        self.assertEqual(target.short_url, "https://b23.tv/AbCdEf1")

    def test_extract_av_id(self) -> None:
        target = extract_bili_target("老视频 av170001")
        self.assertIsNotNone(target)
        assert target is not None
        self.assertEqual(target.aid, 170001)

    def test_wbi_signing_deterministic(self) -> None:
        img_key = "7cd084941338484aae1ad9425b84077c"
        sub_key = "4932caff0ff746eab6f01bf08b70ac45"
        mixin = compute_mixin_key(img_key, sub_key)
        self.assertEqual(len(mixin), 32)
        signed = sign_wbi_params({"bvid": "BV1xx411c7mD", "cid": 12345}, img_key, sub_key, wts=1700000000)
        self.assertEqual(signed["wts"], 1700000000)
        self.assertEqual(len(signed["w_rid"]), 32)

    def test_select_sample_indices(self) -> None:
        self.assertEqual(select_sample_indices(5, 10), [0, 1, 2, 3, 4])
        sampled = select_sample_indices(100, 12)
        self.assertEqual(len(sampled), 12)
        self.assertEqual(sampled[0], 0)
        self.assertEqual(sampled[-1], 99)
        self.assertEqual(sampled, sorted(set(sampled)))

    def test_crop_sprite_frame(self) -> None:
        # Build a 2x2 grid sprite sheet (320x180) with distinct colors per cell
        sheet = Image.new("RGB", (320, 180), (0, 0, 0))
        red_tile = Image.new("RGB", (160, 90), (220, 20, 20))
        blue_tile = Image.new("RGB", (160, 90), (20, 20, 220))
        sheet.paste(red_tile, (0, 0))
        sheet.paste(blue_tile, (160, 90))  # index 3 -> row 1, col 1

        jpeg_bytes = crop_sprite_frame(sheet, local_index=3, x_len=2, y_len=2, x_size=160, y_size=90)
        with Image.open(io.BytesIO(jpeg_bytes)) as cropped:
            self.assertEqual(cropped.size, (160, 90))
            r, g, b = cropped.getpixel((80, 45))
            self.assertGreater(b, 180)
            self.assertLess(r, 60)

    def test_format_seconds(self) -> None:
        self.assertEqual(format_seconds(65), "01:05")
        self.assertEqual(format_seconds(3661), "01:01:01")

    def test_compute_dynamic_keyframe_count(self) -> None:
        self.assertEqual(compute_dynamic_keyframe_count(30, 12), 4)
        self.assertEqual(compute_dynamic_keyframe_count(240, 12), 6)
        self.assertEqual(compute_dynamic_keyframe_count(600, 12), 10)
        self.assertEqual(compute_dynamic_keyframe_count(1500, 12), 12)
        self.assertEqual(compute_dynamic_keyframe_count(600, 5), 5)
        self.assertEqual(compute_dynamic_keyframe_count(600, 0), 0)


class TestCacheAndCardRenderer(unittest.TestCase):
    def test_sqlite_cache_roundtrip_and_expiry(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            store = SummaryCacheStore(Path(tmp_dir) / "cache.db")
            payload = {"video_info": {"bvid": "BV1xx411c7mD"}, "summary": {"one_sentence_summary": "测试总结"}}
            store.set("BV1xx411c7mD", 1, payload)
            hit = store.get("BV1xx411c7mD", 1, ttl_hours=24)
            self.assertEqual(hit, payload)
            self.assertIsNone(store.get("BV1xx411c7mD", 1, ttl_hours=0))

    def test_card_data_and_plain_text_fallback(self) -> None:
        video_info = {
            "bvid": "BV1xx411c7mD",
            "title": "十分钟搞懂多模态视频总结",
            "part_title": "",
            "page": 1,
            "total_pages": 1,
            "owner_name": "测试UP主",
            "cover_url": "https://i0.hdslb.com/bfs/archive/test.jpg",
            "duration_str": "10:15",
            "view_count": 128500,
            "like_count": 6400,
        }
        summary = {
            "one_sentence_summary": "用 64kbps 纯音频加雪碧图抽帧即可低成本完成 B 站视频总结。",
            "category": "硬核科普",
            "highlights": ["音频涵盖绝大多数口播信息", "雪碧图补齐画面与 PPT 上下文"],
            "timeline": [
                {"timestamp": "00:00", "title": "背景痛点", "detail": "直接下 1080P 视频既慢又贵。"},
                {"timestamp": "04:30", "title": "核心方案", "detail": "DASH 音频流配合 videoshot 抽帧。"},
            ],
            "has_sponsor": True,
            "sponsor_note": "06:10~07:00 插入某云服务器推广。",
            "worth_watching_score": 9,
            "worth_watching_reason": "干货密度高，可直接抄架构。",
            "tags": ["AstrBot", "Gemini", "B站"],
        }
        card_data = build_card_data(
            video_info,
            summary,
            elapsed_sec=4.2,
            total_tokens=3334,
            from_cache=False,
        )
        self.assertIn("12.8万", card_data["stats_text"])
        self.assertEqual(card_data["footnote_text"], "解析耗时 4.2s · Token 消耗 3,334")
        self.assertIn("{{ footnote_text }}", SUMMARY_CARD_TEMPLATE)
        plain = format_plain_text_summary(card_data)
        self.assertIn("十分钟搞懂多模态视频总结", plain)
        self.assertIn("⚠️ 恰饭提醒", plain)
        self.assertIn("[04:30] 核心方案", plain)
        self.assertIn("解析耗时 4.2s · Token 消耗 3,334", plain)
        self.assertNotIn("雪碧图", plain.splitlines()[-1])
        self.assertNotIn("纯音频", plain.splitlines()[-1])

    def test_conf_schema_valid_json(self) -> None:
        schema_path = PLUGIN_DIR / "_conf_schema.json"
        data = json.loads(schema_path.read_text(encoding="utf-8"))
        self.assertIn("gemini_api_key", data)
        self.assertIn("sessdata", data)
        self.assertIn("render_image_card", data)


if __name__ == "__main__":
    unittest.main()
