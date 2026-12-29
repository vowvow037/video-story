# 🎬 video-story

**甩一个视频链接，30 秒直接拿到纯文字文案。**  
不用自己看长视频、不用手动找工具下视频、不用装 FFmpeg、不用配 Python 环境，**开箱即用，不留垃圾文件。**

> 专为自媒体创作者、内容拆解、AI 工作流打造的「即插即用」视频文案提取 Skill。

---

## 🎯 为什么你需要它？（直击痛点）

- **看视频太慢，想直接看字？** → 丢个链接（抖音 / 小红书 / B站 / YouTube / TikTok），自动把口播变成纯文字，直接发在对话里。
- **抖音/小红书分享口令带一堆乱码？** → 直接整段复制粘贴进来，自动提取链接 + 免 Cookie 无水印直连下载，不卡壳。
- **十几分钟的长视频怕接口超时？** → 内置预置 FFmpeg 自动按 **5 分钟** 切分，多段并发转写后按时间顺序完美拼接。
- **电脑被塞满几十 MB 的视频垃圾？** → 提取完音频**默认自动删除原视频**，干干净净（需要留档再按需保留）。
- **怕和项目里其他 Skill 冲突串味？** → 密钥只读本文件夹的 `.env`，完全物理隔离，零全局污染。

---

## ⚡ 3 步直接开用（最快 1 分钟跑通）

### 1. 装好 `uv`（唯一需要的一个工具）
- **Windows (PowerShell)**：
  ```powershell
  powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
  ```
- **macOS / Linux**：
  ```bash
  curl -LsSf https://astral.sh/uv/install.sh | sh
  ```

### 2. 放进你的项目
在 Codex 中输入一行命令直接安装（或直接把本仓库放进你项目的 `.agents/skills/video-story/`）：
```text
$skill-installer install https://github.com/vowvow037/video-story
```

### 3. 填上你的云端密钥
进入 `video-story` 文件夹，把 `.env.example` 复制重命名为 **`.env`**，填入密钥（以硅基流动 SiliconFlow 为例）：
```ini
SENSEVOICE_API_URL=https://api.siliconflow.cn/v1/audio/transcriptions
SENSEVOICE_API_KEY=sk-你的云端密钥
SENSEVOICE_MODEL=FunAudioLLM/SenseVoiceSmall
```
> 其他网关或自建 FunASR 服务配置见 [references/cloud-api-setup.md](./references/cloud-api-setup.md)。

---

## 🚀 日常怎么用？

在 **Codex / Antigravity / WorkBuddy** 等工具里，直接输入：

- **只要文案（默认自动删视频，直接对话返回）**：
  ```text
  $video-story https://v.douyin.com/xxxxxx/
  ```
- **想顺便把原视频存下来**（自动存进当前项目的 `/视频内容/视频/`）：
  ```text
  $video-story https://v.douyin.com/xxxxxx/ 保留视频
  ```
- **想顺便生成 `.txt` 文案文件**（自动存进当前项目的 `/视频内容/文案/`）：
  ```text
  $video-story https://v.douyin.com/xxxxxx/ 保存txt
  ```

---

## ⚙️ 技术原理与执行流程

```text
  视频链接 / 分享口令 / 本地视频
               │
               ▼
  [1] 独立配置校验 (仅读取当前 Skill 目录下的 .env，绝不串味)
               │
               ▼
  [2] 视频获取 (抖音免 Cookie 直连 / yt-dlp + 浏览器 Cookie 兜底)
      └─▶ 暂存至 <项目根目录>/视频内容/视频/
               │
               ▼
  [3] 预置 FFmpeg 拆音切片 (零手动安装，PEP 723 自动预置)
      ├─ 提取 16kHz 单声道清晰人声
      ├─ 长视频自动按 5 分钟 (300s) 切片
      └─ 提取完毕默认立即删除原视频（加 --keep-video 可保留）
               │
               ▼
  [4] 云端并发转写 (SenseVoiceSmall)
      ├─ 多分段并发上传 + 指数退避重试
      └─ 按时间顺序拼接 + 自动清洗标签与杂音 Emoji
               │
               ▼
  [5] 结果交付
      ├─ 默认：直接对话返回
      └─ 可选：加 --save-txt 生成至 <项目根目录>/视频内容/文案/<标题>.txt
```

### 命令行独立调试（可选）
```powershell
# 检查配置与预置 FFmpeg 是否就绪
uv run scripts/video_to_copy.py --check-config

# 提取文案（可选 --keep-video / --save-txt / --cookies-from-browser edge）
uv run scripts/video_to_copy.py "https://v.douyin.com/xxxxxx/"
```

---

## 📁 目录结构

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
