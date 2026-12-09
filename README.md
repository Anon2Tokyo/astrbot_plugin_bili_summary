# astrbot_plugin_bili_summary

基于 **AstrBot** 的 B 站视频多模态总结插件：直接拉取 B 站 **低码率纯音频轨（64kbps DASH）** + **雪碧图（videoshot）按时间戳均匀裁剪的关键帧** + **视频基础元数据**，一次性喂给 **Gemini 原生多模态大模型**，生成带 **一句话省流、核心干货、分段时间轴、恰饭提醒与推荐指数** 的高颜值图片卡片。

## ✨ 核心特性

- **原生音画双模态理解**：无需下载庞大的 1080P 视频，也不强依赖 B 站 CC 字幕；64kbps 纯音频覆盖 90% 口播信息，雪碧图关键帧（160×90 小图）补全 PPT / 字幕 / 实物画面，Token 成本极低。
- **高颜值图片卡片输出**：使用 Gemini Structured Output（JSON Schema）+ AstrBot 内置 `html_render` 渲染清晰卡片，移动端群聊直接阅读无压力；若渲染服务异常则自动降级为整洁纯文本。
- **多种输入方式**：
  - 支持标准 B 站链接（含 `?p=2` 多分 P）、`BV` 号、`av` 号、`b23.tv` / `bili2233.cn` 短链。
  - 支持 **直接引用** 群友发送的 B 站链接或 QQ/微信小程序卡片后回复 `/bsum`（或 `/busm`）。
- **防刷钱与防风控**：
  - 内置 SQLite 本地缓存，同一 BV 号 + 分 P 在 TTL 内秒回不重复扣费（支持 `-f` / `--force` 强制刷新）。
  - 支持最大视频时长限制（默认 30 分钟），防止超长录播打爆额度。
  - 新视频暂未生成雪碧图时，自动降级为「纯音频 + 元数据」继续总结。
  - 可选填写 B 站 `SESSDATA` Cookie 与自定义代理 / Gemini 反代地址。

## 🚀 使用方式

在群聊或私聊中使用指令 `/bsum`（同时提供 `/busm` 别名）：

```text
/bsum https://www.bilibili.com/video/BV1xx411c7mD
/bsum BV1xx411c7mD
/busm https://b23.tv/xxxxxx
/bsum -f BV1xx411c7mD   # 忽略缓存强制重新总结
```

也可以 **引用** 一条包含 B 站链接或分享卡片的消息，直接发送：

```text
/bsum
```

## ⚙️ 配置说明

安装插件后，在 AstrBot 管理面板的插件配置中按需填写：

| 配置项 | 类型 | 默认值 | 说明 |
| :--- | :--- | :--- | :--- |
| `gemini_api_key` | string | `""` | 使用 AI Studio 时必填；开启 Vertex AI + ADC 时可留空 |
| `gemini_model` | string | `gemini-3.8-flash` | 支持原生音频与图片输入的 Gemini 模型名 |
| `use_vertexai` | bool | `false` | 开启后通过 Google Cloud Vertex AI 调用（支持 GCP 赠金） |
| `vertex_project` | string | `""` | 开启 Vertex AI 时的 GCP Project ID |
| `vertex_location` | string | `global` | Vertex AI 区域，默认 `global` |
| `gemini_base_url` | string | `""` | 可选，Gemini API 自定义反代地址 |
| `gemini_proxy` | string | `""` | 可选，访问 Gemini 的代理（如 `http://127.0.0.1:7890`） |
| `sessdata` | string | `""` | 可选，B 站 `SESSDATA` Cookie，填后更稳不易风控 |
| `bili_proxy` | string | `""` | 可选，访问 B 站的代理（国内部署通常留空） |
| `max_duration_minutes` | int | `30` | 允许解析的最大视频时长（分钟），`0` 表示不限制 |
| `keyframe_count` | int | `12` | 从雪碧图均匀抽样的关键帧数量，建议 `8~16` |
| `cache_ttl_hours` | int | `24` | 同视频本地缓存有效期（小时），`0` 表示关闭缓存 |
| `render_image_card` | bool | `true` | 是否渲染图片卡片（失败自动降级纯文本） |

## 📦 安装方式

### 方式一：AstrBot 管理面板安装（推荐）
在 AstrBot WebUI -> 插件管理 -> 安装插件，输入本仓库地址：
```text
https://github.com/Anon2Tokyo/astrbot_plugin_bili_summary
```

### 方式二：手动克隆安装
```bash
cd AstrBot/data/plugins
git clone https://github.com/Anon2Tokyo/astrbot_plugin_bili_summary.git
pip install -r astrbot_plugin_bili_summary/requirements.txt
```
重启 AstrBot 后在插件管理中配置 `gemini_api_key` 即可使用。

## 🧠 实现原理

1. **解析与元数据**：解析 `BV`/`av`/`b23.tv` 与分 P，调用 `x/web-interface/view` 获取标题、UP 主、封面、简介与 `cid`。
2. **并发拉取轻量化媒体**：
   - 使用 WBI 签名请求 `x/player/wbi/playurl`（`fnval=16`），选择码率最低的 DASH 音频流（通常为 `30216` / 64kbps）。
   - 请求 `x/player/videoshot` 获取 `10×10` 雪碧图与精确时间戳索引，用 Pillow 均匀裁剪出 N 张独立关键帧 JPEG。
3. **单次多模态请求**：将 `[元数据 + 音频 + (时间戳 + 关键帧) × N]` 通过 `google-genai` SDK 发送给 Gemini，开启 `response_schema` 强制输出结构化 JSON。
4. **卡片渲染与缓存**：使用 Jinja2 HTML 模板通过 AstrBot `html_render` 生成 PNG 卡片并缓存结果。

## 📄 License

[MIT](./LICENSE)
