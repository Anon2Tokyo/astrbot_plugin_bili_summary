"""HTML image card template and plain-text fallback formatter for Bilibili summaries."""

from __future__ import annotations

from typing import Any


SUMMARY_CARD_TEMPLATE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<style>
  * {
    box-sizing: border-box;
    margin: 0;
    padding: 0;
  }
  body {
    width: 780px;
    background: linear-gradient(145deg, #f4f7fb 0%, #eef2f9 100%);
    font-family: "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", "Noto Sans CJK SC", -apple-system, BlinkMacSystemFont, sans-serif;
    color: #1e293b;
    padding: 26px;
    -webkit-font-smoothing: antialiased;
  }
  .card {
    background: #ffffff;
    border-radius: 24px;
    overflow: hidden;
    box-shadow: 0 18px 42px rgba(15, 23, 42, 0.08), 0 2px 6px rgba(15, 23, 42, 0.04);
    border: 1px solid rgba(226, 232, 240, 0.9);
  }
  .hero {
    display: flex;
    gap: 20px;
    padding: 24px 26px 22px;
    background: linear-gradient(135deg, #fff5f8 0%, #f5f9ff 55%, #ffffff 100%);
    border-bottom: 1px solid #f1f5f9;
  }
  .cover-wrap {
    position: relative;
    width: 240px;
    height: 150px;
    border-radius: 16px;
    overflow: hidden;
    flex-shrink: 0;
    background: #e2e8f0;
    box-shadow: 0 8px 20px rgba(251, 114, 153, 0.16);
  }
  .cover-wrap img {
    width: 100%;
    height: 100%;
    object-fit: cover;
    display: block;
  }
  .duration-badge {
    position: absolute;
    right: 8px;
    bottom: 8px;
    background: rgba(15, 23, 42, 0.78);
    color: #ffffff;
    font-size: 13px;
    font-weight: 600;
    padding: 3px 9px;
    border-radius: 8px;
    letter-spacing: 0.3px;
  }
  .hero-info {
    flex: 1;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    min-width: 0;
  }
  .top-badges {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    margin-bottom: 8px;
  }
  .pill-group {
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
  }
  .brand-pill {
    background: linear-gradient(90deg, #fb7299, #ff85a7);
    color: #ffffff;
    font-size: 12px;
    font-weight: 700;
    padding: 4px 10px;
    border-radius: 999px;
    letter-spacing: 0.4px;
  }
  .category-pill {
    background: #eef2ff;
    color: #4338ca;
    font-size: 12px;
    font-weight: 600;
    padding: 4px 10px;
    border-radius: 999px;
  }
  .score-pill {
    background: #0f172a;
    color: #fde047;
    font-size: 13px;
    font-weight: 700;
    padding: 4px 11px;
    border-radius: 999px;
    white-space: nowrap;
  }
  .title {
    font-size: 20px;
    font-weight: 700;
    line-height: 1.38;
    color: #0f172a;
    display: -webkit-box;
    -webkit-line-clamp: 2;
    -webkit-box-orient: vertical;
    overflow: hidden;
  }
  .part-title {
    margin-top: 4px;
    font-size: 13px;
    color: #64748b;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .meta-row {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 12px;
    margin-top: 10px;
    font-size: 13px;
    color: #475569;
  }
  .meta-item {
    display: inline-flex;
    align-items: center;
    gap: 4px;
  }
  .bvid {
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    background: #f1f5f9;
    color: #334155;
    padding: 2px 7px;
    border-radius: 6px;
    font-size: 12px;
  }

  .body {
    padding: 22px 26px 24px;
    display: flex;
    flex-direction: column;
    gap: 20px;
  }

  .tldr-box {
    background: linear-gradient(135deg, #fff1f5 0%, #f8fafc 100%);
    border-left: 5px solid #fb7299;
    border-radius: 14px;
    padding: 16px 18px;
  }
  .section-label {
    font-size: 14px;
    font-weight: 700;
    color: #fb7299;
    margin-bottom: 8px;
    display: flex;
    align-items: center;
    gap: 6px;
    letter-spacing: 0.3px;
  }
  .section-label.blue {
    color: #0284c7;
  }
  .section-label.indigo {
    color: #4f46e5;
  }
  .tldr-text {
    font-size: 16px;
    line-height: 1.65;
    font-weight: 600;
    color: #0f172a;
  }
  .reason-text {
    margin-top: 8px;
    font-size: 13.5px;
    color: #475569;
    line-height: 1.5;
  }

  .highlights {
    list-style: none;
    display: flex;
    flex-direction: column;
    gap: 10px;
  }
  .highlights li {
    position: relative;
    padding: 11px 14px 11px 32px;
    background: #f8fafc;
    border-radius: 12px;
    font-size: 14.5px;
    line-height: 1.58;
    color: #1e293b;
    border: 1px solid #eef2f6;
  }
  .highlights li::before {
    content: "";
    position: absolute;
    left: 14px;
    top: 19px;
    width: 8px;
    height: 8px;
    border-radius: 50%;
    background: #00aeec;
  }

  .timeline {
    display: flex;
    flex-direction: column;
    gap: 12px;
  }
  .timeline-item {
    display: flex;
    align-items: flex-start;
    gap: 12px;
    padding: 12px 14px;
    border-radius: 12px;
    background: #ffffff;
    border: 1px solid #e2e8f0;
  }
  .ts-badge {
    flex-shrink: 0;
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    font-size: 13px;
    font-weight: 700;
    color: #0369a1;
    background: #e0f2fe;
    padding: 4px 10px;
    border-radius: 8px;
    min-width: 64px;
    text-align: center;
    margin-top: 1px;
  }
  .tl-content {
    flex: 1;
    min-width: 0;
  }
  .tl-title {
    font-size: 15px;
    font-weight: 700;
    color: #0f172a;
    margin-bottom: 3px;
  }
  .tl-detail {
    font-size: 14px;
    line-height: 1.55;
    color: #475569;
  }

  .sponsor-box {
    border-radius: 14px;
    padding: 14px 16px;
    font-size: 14px;
    line-height: 1.55;
    display: flex;
    align-items: flex-start;
    gap: 10px;
  }
  .sponsor-box.warn {
    background: #fffbeb;
    border: 1px solid #fde68a;
    color: #92400e;
  }
  .sponsor-box.clean {
    background: #ecfdf5;
    border: 1px solid #a7f3d0;
    color: #065f46;
  }
  .sponsor-badge {
    flex-shrink: 0;
    font-weight: 700;
    font-size: 13px;
    padding: 2px 9px;
    border-radius: 8px;
  }
  .sponsor-box.warn .sponsor-badge {
    background: #f59e0b;
    color: #ffffff;
  }
  .sponsor-box.clean .sponsor-badge {
    background: #10b981;
    color: #ffffff;
  }

  .footer {
    padding: 16px 26px 20px;
    background: #f8fafc;
    border-top: 1px solid #eef2f6;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    flex-wrap: wrap;
  }
  .tags {
    display: flex;
    gap: 8px;
    flex-wrap: wrap;
  }
  .tag {
    font-size: 12px;
    color: #475569;
    background: #e2e8f0;
    padding: 3px 10px;
    border-radius: 999px;
    font-weight: 500;
  }
  .footnote {
    font-size: 12px;
    color: #94a3b8;
    white-space: nowrap;
  }
</style>
</head>
<body>
  <div class="card">
    <div class="hero">
      <div class="cover-wrap">
        {% if cover_url %}
        <img src="{{ cover_url }}" referrerpolicy="no-referrer" alt="cover" />
        {% endif %}
        <div class="duration-badge">{{ duration_str }}</div>
      </div>
      <div class="hero-info">
        <div>
          <div class="top-badges">
            <div class="pill-group">
              <span class="brand-pill">BILI SUMMARY</span>
              <span class="category-pill">{{ category }}</span>
            </div>
            <span class="score-pill">推荐指数 {{ worth_watching_score }}/10</span>
          </div>
          <div class="title">{{ title }}</div>
          {% if part_title %}
          <div class="part-title">分P：P{{ page }}/{{ total_pages }} {{ part_title }}</div>
          {% endif %}
        </div>
        <div class="meta-row">
          <span class="meta-item">UP：<strong>{{ owner_name }}</strong></span>
          <span class="bvid">{{ bvid }}</span>
          {% if stats_text %}
          <span class="meta-item">{{ stats_text }}</span>
          {% endif %}
        </div>
      </div>
    </div>

    <div class="body">
      <div class="tldr-box">
        <div class="section-label">⚡ 一句话省流</div>
        <div class="tldr-text">{{ one_sentence_summary }}</div>
        {% if worth_watching_reason %}
        <div class="reason-text">💡 观影建议：{{ worth_watching_reason }}</div>
        {% endif %}
      </div>

      {% if highlights %}
      <div>
        <div class="section-label blue">📌 核心干货要点</div>
        <ul class="highlights">
          {% for item in highlights %}
          <li>{{ item }}</li>
          {% endfor %}
        </ul>
      </div>
      {% endif %}

      {% if timeline %}
      <div>
        <div class="section-label indigo">⏱️ 分段时间轴</div>
        <div class="timeline">
          {% for seg in timeline %}
          <div class="timeline-item">
            <div class="ts-badge">{{ seg.timestamp }}</div>
            <div class="tl-content">
              <div class="tl-title">{{ seg.title }}</div>
              <div class="tl-detail">{{ seg.detail }}</div>
            </div>
          </div>
          {% endfor %}
        </div>
      </div>
      {% endif %}

      <div class="sponsor-box {{ 'warn' if has_sponsor else 'clean' }}">
        <span class="sponsor-badge">{{ '恰饭提醒' if has_sponsor else '无明显推广' }}</span>
        <div>{{ sponsor_note }}</div>
      </div>
    </div>

    <div class="footer">
      <div class="tags">
        {% for tag in tags %}
        <span class="tag"># {{ tag }}</span>
        {% endfor %}
      </div>
      <div class="footnote">
        {{ mode_note }} · {{ model_name }} · {{ elapsed_str }}{% if from_cache %} (缓存命中){% endif %}
      </div>
    </div>
  </div>
</body>
</html>
"""


def format_count(num: int) -> str:
    """Format large counts into compact Chinese units (e.g., 12.3万)."""
    if num >= 100_000_000:
        return f"{num / 100_000_000:.1f}亿"
    if num >= 10_000:
        return f"{num / 10_000:.1f}万"
    return str(num)


def build_card_data(
    video_info: dict[str, Any],
    summary: dict[str, Any],
    *,
    model_name: str,
    keyframe_count: int,
    elapsed_sec: float,
    from_cache: bool = False,
) -> dict[str, Any]:
    """Build template context dictionary for SUMMARY_CARD_TEMPLATE."""
    view_count = int(video_info.get("view_count") or 0)
    like_count = int(video_info.get("like_count") or 0)
    stats_parts: list[str] = []
    if view_count > 0:
        stats_parts.append(f"播放 {format_count(view_count)}")
    if like_count > 0:
        stats_parts.append(f"点赞 {format_count(like_count)}")

    mode_note = (
        f"纯音频 + {keyframe_count} 帧雪碧图"
        if keyframe_count > 0
        else "纯音频 + 元数据"
    )

    return {
        "bvid": video_info.get("bvid", ""),
        "title": video_info.get("title", ""),
        "part_title": video_info.get("part_title", "")
        if int(video_info.get("total_pages") or 1) > 1
        else "",
        "page": int(video_info.get("page") or 1),
        "total_pages": int(video_info.get("total_pages") or 1),
        "owner_name": video_info.get("owner_name", "未知 UP 主"),
        "cover_url": video_info.get("cover_url", ""),
        "duration_str": video_info.get("duration_str", "00:00"),
        "stats_text": " · ".join(stats_parts),
        "category": summary.get("category", "视频总结"),
        "one_sentence_summary": summary.get("one_sentence_summary", ""),
        "highlights": summary.get("highlights") or [],
        "timeline": summary.get("timeline") or [],
        "has_sponsor": bool(summary.get("has_sponsor", False)),
        "sponsor_note": summary.get("sponsor_note", "未发现明显推广/恰饭内容。"),
        "worth_watching_score": int(summary.get("worth_watching_score") or 7),
        "worth_watching_reason": summary.get("worth_watching_reason", ""),
        "tags": summary.get("tags") or [],
        "mode_note": mode_note,
        "model_name": model_name,
        "elapsed_str": f"{elapsed_sec:.1f}s",
        "from_cache": from_cache,
    }


def format_plain_text_summary(card_data: dict[str, Any]) -> str:
    """Render a clean plain-text summary as a fallback if image rendering fails."""
    lines = [
        f"📺 {card_data['title']}",
        f"UP主：{card_data['owner_name']} | 时长：{card_data['duration_str']} | {card_data['bvid']} | 推荐指数：{card_data['worth_watching_score']}/10",
        "",
        f"⚡ 一句话省流：{card_data['one_sentence_summary']}",
    ]
    if card_data.get("worth_watching_reason"):
        lines.append(f"💡 观影建议：{card_data['worth_watching_reason']}")

    highlights = card_data.get("highlights") or []
    if highlights:
        lines.append("\n📌 核心干货：")
        for item in highlights:
            lines.append(f"• {item}")

    timeline = card_data.get("timeline") or []
    if timeline:
        lines.append("\n⏱️ 分段时间轴：")
        for seg in timeline:
            lines.append(f"[{seg['timestamp']}] {seg['title']}：{seg['detail']}")

    sponsor_prefix = "⚠️ 恰饭提醒" if card_data.get("has_sponsor") else "✅ 推广检测"
    lines.append(f"\n{sponsor_prefix}：{card_data['sponsor_note']}")

    tags = card_data.get("tags") or []
    if tags:
        lines.append("\n标签：" + " ".join(f"#{t}" for t in tags))

    cache_hint = "（缓存命中）" if card_data.get("from_cache") else ""
    lines.append(
        f"\n—— {card_data['mode_note']} | {card_data['model_name']} | {card_data['elapsed_str']}{cache_hint}"
    )
    return "\n".join(lines)
