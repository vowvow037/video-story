# video-story — 视频文案提取 Skill

> **一句话介绍**：丢一个视频链接（抖音 / 小红书 / B站 / YouTube / TikTok 等）或本地视频，自动完成 **下载 → 拆音切片 → 云端 `SenseVoiceSmall` 并发转写 → 对话返回纯文字文案**。
>
> 零全局依赖、开箱即用、多 Skill 物理隔离。

---

## 工作原理与技术流程

```text
  视频链接 / 分享口令 / 本地视频
               │
               ▼
  [1] 前置校验 (仅读取当前 Skill 目录下的 .env)
               │
               ▼
  [2] 媒体获取 (抖音免 Cookie 无水印直连 / yt-dlp + 浏览器 Cookie 兜底)
      └─▶ 暂存至 <项目根目录>/视频内容/视频/
               │
               ▼
  [3] 音频提取与分段 (内置预置 FFmpeg，无需手动安装)
      ├─ 提取 16kHz 单声道清晰人声
      ├─ 长视频自动按 5 分钟 (300s) 切片
      └─ 提取完毕默认立即删除原视频（加 --keep-video 可保留）
               │
               ▼
  [4] 云端并发转写 (SenseVoiceSmall)
      ├─ 多分段并发上传 + 指数退避重试
      └─ 按时间顺序拼接 + 自动清洗情感/事件标签与 Emoji
               │
               ▼
  [5] 结果交付
      ├─ 默认：直接在对话中以 ```文案内容``` 返回
      └─ 可选：加 --save-txt 生成至 <项目根目录>/视频内容/文案/<标题>.txt
```

### 核心特性
- **零环境折腾**：基于 **PEP 723 (`uv run`)** + **`imageio-ffmpeg`**，首次运行自动缓存依赖与预置 FFmpeg，不用手动配 Python 虚拟环境，也不用装系统级 FFmpeg。
- **物理隔离不串味**：配置只读本 Skill 文件夹内的 `.env`，绝不读取系统环境变量或业务项目 `.env`；配合 `agents/openai.yaml` 关闭隐式乱触发，只响应 `$video-story` / `/video-story` / `视频文案提取` 显式调用。
- **长视频稳定不超时**：超过 5 分钟的长视频自动切分并发请求云端，避免单次上传超限。

---

## 快速上手（3 步即用）

### 第 1 步：安装 `uv`（唯一前置工具）
- **Windows (PowerShell)**：
  ```powershell
  powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
  ```
- **macOS / Linux**：
  ```bash
  curl -LsSf https://astral.sh/uv/install.sh | sh
  ```

### 第 2 步：安装到你的项目
将本仓库放到你项目的 `.agents/skills/video-story/` 目录下（或直接用 Codex 一键安装）：
```text
$skill-installer install https://github.com/vowvow037/video-story
```

### 第 3 步：配置云端 `SenseVoiceSmall` 密钥
进入 `video-story` 文件夹，把 `.env.example` 复制重命名为 **`.env`**，填入你的云端接口与密钥（以硅基流动 SiliconFlow 为例）：
```ini
SENSEVOICE_API_URL=https://api.siliconflow.cn/v1/audio/transcriptions
SENSEVOICE_API_KEY=sk-你的云端密钥
SENSEVOICE_MODEL=FunAudioLLM/SenseVoiceSmall
```
> 其他网关或自建 FunASR 服务配置方式见 [references/cloud-api-setup.md](./references/cloud-api-setup.md)。

---

## 日常使用方式

在支持 Agent Skills 的工具（**Codex / Antigravity / WorkBuddy** 等）中直接唤起：

- **默认极速模式**（提取完自动删除视频，仅在对话返回 ` ```文案``` `）：
  ```text
  $video-story https://v.douyin.com/xxxxxx/
  ```
- **保留原视频**（视频存入当前项目的 `/视频内容/视频/`）：
  ```text
  $video-story https://v.douyin.com/xxxxxx/ 保留视频
  ```
- **保存为 `.txt` 文件**（文案存入当前项目的 `/视频内容/文案/`）：
  ```text
  $video-story https://v.douyin.com/xxxxxx/ 保存txt
  ```

### 命令行独立运行（可选）
```powershell
# 检查配置与预置 FFmpeg 是否就绪
uv run scripts/video_to_copy.py --check-config

# 提取文案（可选 --keep-video / --save-txt / --cookies-from-browser edge）
uv run scripts/video_to_copy.py "https://v.douyin.com/xxxxxx/"
```

---

## 目录结构

```text
video-story/
├── SKILL.md                        # Skill 核心指令与触发规范
├── .env.example                    # 专属云端配置模板（复制为 .env 使用）
├── .gitignore                      # 自动忽略 .env 密钥与本地媒体产物
├── agents/
│   └── openai.yaml                 # Codex 显式调用策略与中文显示名
├── scripts/
│   └── video_to_copy.py            # 核心流水线（下载 + FFmpeg切片 + 云端并发转写）
└── references/
    └── cloud-api-setup.md          # 各云端平台 / 自建服务配置手册
```
