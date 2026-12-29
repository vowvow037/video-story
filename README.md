# video-story — 视频文案提取 (即插即用独立 Skill)

GitHub: https://github.com/vowvow037/video-story

零全局污染、即插即用的视频转文案 Skill：
**解析视频链接下载至临时区 → 内置预置 FFmpeg 拆音并按 5 分钟自动分段 → 并发请求云端 `SenseVoiceSmall` → 自动清理临时视频并在对话返回 ` ```文案``` `**。

- **视频默认自动删除（极速不占空间）**：默认优先拉取轻量媒体/音轨流并在转写后自动删除；若用户需要保存原片，按需加上“保留视频”（`--keep-video`），高清原片将归档至 `<当前项目根目录>/视频内容/视频/`。
- **文案默认对话返回，可选落盘**：默认在对话中用 ` ```内容``` ` 包裹输出；若用户需要保存文件，按需加上“保存txt”（`--save-txt`），自动生成至 `<当前项目根目录>/视频内容/文案/<标题>.txt`。

---

## 为什么这套结构完全独立、互不影响？

1. **零全局安装**：无后台常驻进程、不写全局配置、不全局 `pip install`（由 `uv run` 自动按脚本路径隔离缓存依赖与内置 `ffmpeg`）。
2. **配置跟 Skill 自身走**：脚本通过 `dotenv_values` **只读取当前 Skill 文件夹内部的 `.env`**，完全忽略系统全局环境变量和业务项目根目录的 `.env`。哪怕同一个项目里放 5 个同样逻辑的 Skill，各自配不同的 API Key 也 100% 互不干扰。
3. **仅响应 `$` / `/` 显式调用**：内置 `agents/openai.yaml`（`allow_implicit_invocation: false`），平时聊天绝不乱触发、不与其他类似 Skill 冲突。支持输入 `/video-story`、`$video-story` 或搜索中文 `视频文案提取` 唤起。

---

## 目录结构

```text
你的项目或仓库根目录/
├── .gitignore
├── README.md
└── .agents/
    └── skills/
        └── video-story/                            # 独立自包含的 Skill 本体
            ├── SKILL.md                            # Skill 指令定义
            ├── .env.example                        # 专属配置模板（复制为同目录 .env）
            ├── agents/
            │   └── openai.yaml                     # Codex 显式 $ 调用策略（禁止隐式乱触发）
            ├── scripts/
            │   └── video_to_copy.py                # 核心流水线（内置 FFmpeg + 5分钟切片并发 + 抖音免Cookie直连）
            └── references/
                └── cloud-api-setup.md              # 云端 SenseVoiceSmall 接口配置参考
```

---

## 首次使用前置准备（仅 2 步）

1. 确保电脑装有 `uv`：
   - Windows: `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`
   - macOS / Linux: `curl -LsSf https://astral.sh/uv/install.sh | sh`
2. 进入 `.agents/skills/video-story/` 目录，将 `.env.example` 复制重命名为 **`.env`**，填入你的云端密钥：
   ```ini
   SENSEVOICE_API_URL=https://api.siliconflow.cn/v1/audio/transcriptions
   SENSEVOICE_API_KEY=sk-你的云端密钥
   SENSEVOICE_MODEL=FunAudioLLM/SenseVoiceSmall
   ```

---

## 常用口令示例

- **默认（只拿文案，自动删视频、不生成 txt）**：
  `$video-story https://v.douyin.com/xxxxxx/`
- **可选保留视频到 `/视频内容/视频/`**：
  `$video-story https://v.douyin.com/xxxxxx/ 保留视频`
- **可选同时保留视频 + 保存文案到 `/视频内容/文案/`**：
  `$video-story https://v.douyin.com/xxxxxx/ 保留视频并保存txt`
