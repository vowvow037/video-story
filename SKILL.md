---
name: video-story
description: >-
  【视频文案提取】Extract text copy from online videos (Douyin, Xiaohongshu,
  Bilibili, YouTube, TikTok, etc.) or local videos via bundled FFmpeg 5-minute
  audio chunking and this skill's isolated cloud SenseVoiceSmall configuration.
  Deletes temporary downloaded video by default, with optional flags to keep
  video in /视频内容/视频/ or save copy txt in /视频内容/文案/.
---

# SenseVoiceSmall 视频转文案 (独立即插即用版)

本 Skill **完全自包含且与其他 Skill 物理隔离**：
- 仅读取**本 `SKILL.md` 同级目录下的 `.env`**（绝不读取全局环境变量或其他目录的 `.env`）；
- **默认自动清理视频（极速模式）**：默认拉取轻量流/音频流至临时区，拆音转写完成后**自动删除下载的媒体文件**，不在项目里留垃圾文件；仅当用户明确要求保留视频时，才加 `--keep-video` 存入 `<当前项目根目录>/视频内容/视频/`；
- **默认对话直接返回文案**：仅当用户明确要求生成本地文案文件时，才加 `--save-txt` 存入 `<当前项目根目录>/视频内容/文案/`。

## 第 1 步：前置配置检查（必做）

将 `<本SKILL目录>` 替换为本 `SKILL.md` 所在的实际文件夹路径，将 `<当前项目根目录>` 替换为用户当前打开的工作区根目录：

```powershell
uv run "<本SKILL目录>/scripts/video_to_copy.py" --check-config --project-root "<当前项目根目录>"
```

- **若返回 `"ready": false`（退出码 `2`）**：**立即停止执行**，提示用户将本 Skill 目录内的 [.env.example](./.env.example) 复制为 `<本SKILL目录>/.env`，并填入 `SENSEVOICE_API_URL` 与 `SENSEVOICE_API_KEY`。详细填法见 [cloud-api-setup.md](./references/cloud-api-setup.md)。

## 第 2 步：按用户意图选择参数运行流水线

```powershell
# 1. 默认极速模式（不保留视频、不生成 txt，转写完自动清理临时文件，仅返回文案）
uv run "<本SKILL目录>/scripts/video_to_copy.py" "<视频链接或带口令的分享文本>" --project-root "<当前项目根目录>"

# 2. 可选保留原视频：仅当用户明确要求“保留视频/下载保存视频”时，加上 --keep-video（保存至 <当前项目根目录>/视频内容/视频/）
uv run "<本SKILL目录>/scripts/video_to_copy.py" "<视频链接或带口令的分享文本>" --project-root "<当前项目根目录>" --keep-video

# 3. 可选保存 txt：仅当用户明确要求“保存文案/生成 txt”时，加上 --save-txt（保存至 <当前项目根目录>/视频内容/文案/；可与 --keep-video 组合使用）
uv run "<本SKILL目录>/scripts/video_to_copy.py" "<视频链接或带口令的分享文本>" --project-root "<当前项目根目录>" --save-txt

# 4. 平台登录态突破（小红书 / B站等受限链接）：指定浏览器 Cookie 或 cookies.txt
uv run "<本SKILL目录>/scripts/video_to_copy.py" "<视频链接>" --project-root "<当前项目根目录>" --cookies-from-browser edge
```

## 第 3 步：返回文案格式（严格遵守）

1. **默认直接返回到对话中**，用三个反引号代码块包裹完整文案：
   ````markdown
   ```
   这里放转写出的完整文案内容
   ```
   ````
2. 若用户要求了 `--keep-video` 或 `--save-txt`，在代码块下方附上对应保存在 `/视频内容/视频/` 或 `/视频内容/文案/` 的文件链接；用户未要求时，**不要**擅自添加 `--keep-video` 或 `--save-txt`。
