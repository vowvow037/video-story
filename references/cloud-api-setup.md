# 云端 SenseVoiceSmall 配置参考手册

> **物理隔离说明**：本 Skill **只读取自身目录（即本 `references/` 的上一级目录）下的 `.env` 文件**，不会读取电脑全局环境变量，也不会读取业务项目根目录的 `.env`。即使你在同一个项目里放了多个同逻辑的 Skill，每个 Skill 的密钥和接口也完全独立、互不影响。

---

## 一、硅基流动 SiliconFlow（默认推荐）

在当前 Skill 目录下创建 `.env` 并写入：

```ini
SENSEVOICE_API_URL=https://api.siliconflow.cn/v1/audio/transcriptions
SENSEVOICE_API_KEY=sk-你的硅基流动密钥
SENSEVOICE_API_FORMAT=openai
SENSEVOICE_MODEL=FunAudioLLM/SenseVoiceSmall
```

---

## 二、其他 OpenAI 兼容网关（OneAPI / NewAPI / 模力方舟 / vLLM）

```ini
SENSEVOICE_API_URL=https://你的网关地址/v1/audio/transcriptions
SENSEVOICE_API_KEY=sk-你的密钥
SENSEVOICE_API_FORMAT=openai
SENSEVOICE_MODEL=FunAudioLLM/SenseVoiceSmall
```

---

## 三、自建 SenseVoice / FunASR FastAPI 服务

```ini
SENSEVOICE_API_URL=http://你的服务器IP:8000/api/v1/asr
# 若自建接口无鉴权，必须显式写 EMPTY（留空会被拦截视为未配置）
SENSEVOICE_API_KEY=EMPTY
SENSEVOICE_API_FORMAT=funasr
SENSEVOICE_LANGUAGE=auto
```

---

## 四、离线内置 FFmpeg（可选）

默认通过 `uv` 自动预置 `imageio-ffmpeg`，无需手动安装。若在纯内网离线机器使用，可将静态 `ffmpeg.exe`（macOS/Linux 为 `ffmpeg`）放到本 Skill 目录的 `bin/` 文件夹下（`<本Skill目录>/bin/ffmpeg.exe`），脚本会优先调用它。
