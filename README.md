# video-story

平时刷抖音、小红书、B站看到不错的内容，想把口播文案扒下来自己看或做整理，以前得自己找工具下视频、再本地拆音频、再找地方转文字，太折腾了。

所以我干脆写了这个即插即用的 Skill：丢一个视频链接进去，自动完成**下载 → 拆音切片 → 云端 `SenseVoiceSmall` 转写**，直接把纯文字文案吐回对话框里。

---

## 我做这个工具时解决的几个痛点

- **不想装一堆环境**：脚本用了 PEP 723（`uv run`），内置了 `imageio-ffmpeg`，不用手动配 Python 虚拟环境，也不用自己装系统级 FFmpeg。
- **不想硬盘被视频塞满**：提取完音频后，**默认自动把下载的视频删掉**，只留干净的文案；如果某条视频确实想留着，再加一句 `保留视频` 就行。
- **抖音口令直接粘**：平时从手机复制出来的分享文本带一堆乱码和中文，不用手动删，整段丢进去会自动提取链接，并走免 Cookie 无水印直连下载。
- **长视频不超时**：超过 5 分钟的视频会自动用 FFmpeg 按 5 分钟一段切开，并发发给云端识别，最后按顺序拼好。
- **多个 Skill 不打架**：配置只读当前文件夹里的 `.env`，不碰全局环境变量；配合 `agents/openai.yaml` 关掉了隐式触发，只有敲 `$video-story` 或 `/video-story` 时才会跑。

---

## 怎么用（3 步跑通）

### 1. 装一个 `uv`
脚本靠它自动拉依赖，装一次就行：

- **Windows (PowerShell)**：
  ```powershell
  powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
  ```
- **macOS / Linux**：
  ```bash
  curl -LsSf https://astral.sh/uv/install.sh | sh
  ```

### 2. 放进你的项目
在 Codex 里直接装进当前项目（或者手动把仓库放进 `.agents/skills/video-story/`）：
```text
$skill-installer install https://github.com/vowvow037/video-story
```

### 3. 配好你自己的云端 Key
进到 `video-story` 目录，把 `.env.example` 复制改名为 `.env`，填上你的云端接口和 Key（我默认用的是硅基流动 SiliconFlow）：
```ini
SENSEVOICE_API_URL=https://api.siliconflow.cn/v1/audio/transcriptions
SENSEVOICE_API_KEY=sk-你的云端密钥
SENSEVOICE_MODEL=FunAudioLLM/SenseVoiceSmall
```
> 如果你用的是自己的 FunASR 服务或其他网关，可以参考 [references/cloud-api-setup.md](./references/cloud-api-setup.md)。

---

## 平时怎么喊它干活

在 **Codex / Antigravity / WorkBuddy** 里直接用：

- **只要文案（默认自动删视频，直接对话返回）**：
  ```text
  $video-story https://v.douyin.com/xxxxxx/
  ```
- **想把原视频留下来**（存到当前项目的 `/视频内容/视频/`）：
  ```text
  $video-story https://v.douyin.com/xxxxxx/ 保留视频
  ```
- **想顺便存成 `.txt`**（存到当前项目的 `/视频内容/文案/`）：
  ```text
  $video-story https://v.douyin.com/xxxxxx/ 保存txt
  ```

---

## 底层是怎么跑的

```text
  视频链接 / 分享口令 / 本地视频
               │
               ▼
  [1] 检查配置 (只读当前 Skill 目录下的 .env)
               │
               ▼
  [2] 下载视频 (抖音免 Cookie 直连 / yt-dlp + 浏览器 Cookie 兜底)
      └─▶ 暂存至 <项目根目录>/视频内容/视频/
               │
               ▼
  [3] FFmpeg 拆音切片 (内置预置，无需手装)
      ├─ 提取 16kHz 单声道音频
      ├─ 长视频按 5 分钟 (300s) 自动切片
      └─ 拆完默认直接删掉原视频（加 --keep-video 才保留）
               │
               ▼
  [4] 云端 SenseVoiceSmall 并发转写
      ├─ 多段并发请求 + 失败重试
      └─ 按顺序拼接，顺手洗掉原始标签和杂音 Emoji
               │
               ▼
  [5] 返回结果
      ├─ 默认：直接对话返回
      └─ 可选：加 --save-txt 存到 <项目根目录>/视频内容/文案/<标题>.txt
```

也可以直接在终端里单跑脚本：
```powershell
# 检查配置和 FFmpeg 状态
uv run scripts/video_to_copy.py --check-config

# 直接提取文案
uv run scripts/video_to_copy.py "https://v.douyin.com/xxxxxx/"
```

---

## 目录说明

```text
video-story/
├── SKILL.md                        # Skill 指令定义
├── .env.example                    # 配置模板（复制成 .env 使用）
├── .gitignore                      # 忽略 .env 和本地视频/文案产物
├── agents/
│   └── openai.yaml                 # Codex 显式调用策略与中文名
├── scripts/
│   └── video_to_copy.py            # 主脚本（下载 + 切片 + 并发转写）
└── references/
    └── cloud-api-setup.md          # 云端接口配置说明
```
