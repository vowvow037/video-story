# /// script
# requires-python = ">=3.10"
# dependencies = [
#   "yt-dlp>=2025.1.1",
#   "imageio-ffmpeg>=0.5.1",
#   "httpx>=0.27.0",
#   "python-dotenv>=1.0.1",
# ]
# ///
"""
SenseVoiceSmall 云端视频转文案独立流水线 (零全局污染 / 多 Skill 物理隔离版)

隔离设计:
- 配置隔离: 仅通过 dotenv_values 读取当前 Skill 自身目录下的 `.env` (或显式 --env-file)，
  绝不读取系统全局环境变量或业务项目根目录 `.env`，多个同逻辑 Skill 并存也 100% 互不影响。
- 环境隔离: 通过 PEP 723 (`uv run`) 按脚本独立缓存虚拟环境与预置 FFmpeg，不污染全局 Python。
- 产物归档: 视频自动归档至当前调用所在项目的 `<项目根目录>/视频内容/视频/`，
  可选 `--save-txt` 保存至 `<项目根目录>/视频内容/文案/`。
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import mimetypes
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from dotenv import dotenv_values

EXIT_OK = 0
EXIT_RUNTIME_ERROR = 1
EXIT_CONFIG_MISSING = 2

PLACEHOLDER_KEYS = {
    "",
    "your_api_key_here",
    "sk-xxxxxxxxxxxxxxxxxxxxxxxx",
    "<your-api-key>",
    "replace_me",
}

SENSEVOICE_TAG_PATTERN = re.compile(r"<\|[^|<>]+?\|>")
# SiliconFlow / FunASR rich_transcription_postprocess 会将情感与背景音标签替换为以下固定 Emoji
SENSEVOICE_EMOJI_PATTERN = re.compile(r"[😊😔😡😰🤢😮🎼👏😀😭🤧😷]+")
URL_EXTRACT_PATTERN = re.compile(r"https?://[^\s\"'<>]+", re.IGNORECASE)


def log(msg: str) -> None:
    """进度日志输出至 stderr，保持 stdout 纯净用于返回文案或 JSON。"""
    print(msg, file=sys.stderr, flush=True)


@dataclass
class CloudConfig:
    api_url: str
    api_key: str
    api_format: str = "openai"  # "openai" | "funasr"
    model: str = "FunAudioLLM/SenseVoiceSmall"
    language: str = "auto"
    concurrency: int = 3
    segment_seconds: int = 300
    timeout_seconds: float = 120.0
    cookies_browser: str = ""
    cookies_file: str = ""
    ffmpeg_path_override: str = ""
    env_file_path: str = ""


@dataclass
class PipelineResult:
    skill_name: str
    title: str
    source: str
    project_root: str
    video_kept: bool
    video_path: str | None
    txt_path: str | None
    chunks_count: int
    elapsed_seconds: float
    transcript: str


def get_skill_dir() -> Path:
    """定位当前脚本所属的 Skill 独立目录 (<skill_dir>/scripts/video_to_copy.py -> <skill_dir>)。"""
    return Path(__file__).resolve().parent.parent


def resolve_project_root(explicit_root: str | None = None) -> Path:
    """
    定位当前调用该 Skill 的业务项目根目录:
    1. 优先使用显式传入的 --project-root
    2. 否则从当前终端工作目录 (cwd) 向上查找包含 .agents / .agent / .codex / .git 的项目根目录
       (自动排除用户主目录)
    3. 兜底返回当前工作目录 (cwd)
    """
    if explicit_root and explicit_root.strip():
        return Path(explicit_root).expanduser().resolve()

    cwd = Path.cwd().resolve()
    home = Path.home().resolve()

    markers = (".agents", ".agent", ".codex", "_agents", "_agent", ".git")
    for candidate in [cwd, *cwd.parents]:
        if candidate == home or candidate == candidate.parent:
            break
        if any((candidate / m).exists() for m in markers):
            return candidate

    return cwd


def normalize_api_url(raw_url: str, api_format: str) -> str:
    url = raw_url.strip()
    if not url:
        return ""
    if api_format == "openai":
        trimmed = url.rstrip("/")
        if trimmed.endswith("/v1"):
            return f"{trimmed}/audio/transcriptions"
    return url


def load_isolated_skill_config(
    explicit_env_file: str | None = None,
    cli_segment_seconds: int | None = None,
    cli_concurrency: int | None = None,
    cli_cookies_browser: str | None = None,
    cli_cookies_file: str | None = None,
    cli_language: str | None = None,
) -> tuple[CloudConfig | None, Path, list[str]]:
    """
    严格局部配置读取:
    仅从当前 Skill 目录自身的 `.env`（或显式传入的 `--env-file`）读取字典，
    不读取也不修改 `os.environ`，彻底杜绝全局环境变量或其他 Skill 配置串味。
    """
    skill_dir = get_skill_dir()
    env_path = (
        Path(explicit_env_file).expanduser().resolve()
        if explicit_env_file
        else (skill_dir / ".env")
    )

    if not env_path.is_file():
        return (
            None,
            env_path,
            [
                f"未找到当前 Skill 专属配置文件: {env_path}",
                f"请将同目录下的 `{skill_dir / '.env.example'}` 复制为 `{env_path}` 并填入云端接口信息。",
            ],
        )

    raw_map = dotenv_values(env_path, encoding="utf-8")
    env_dict: dict[str, str] = {
        k: (v.strip() if isinstance(v, str) else "")
        for k, v in raw_map.items()
        if k is not None
    }

    api_format = (env_dict.get("SENSEVOICE_API_FORMAT") or "openai").lower()
    raw_url = env_dict.get("SENSEVOICE_API_URL", "")
    api_url = normalize_api_url(raw_url, api_format)
    api_key = env_dict.get("SENSEVOICE_API_KEY", "")
    model = env_dict.get("SENSEVOICE_MODEL") or "FunAudioLLM/SenseVoiceSmall"
    language = (cli_language or env_dict.get("SENSEVOICE_LANGUAGE") or "auto").strip()

    try:
        segment_seconds = int(
            cli_segment_seconds
            if cli_segment_seconds is not None
            else (env_dict.get("SENSEVOICE_SEGMENT_SECONDS") or "300")
        )
    except ValueError:
        segment_seconds = 300

    try:
        concurrency = int(
            cli_concurrency
            if cli_concurrency is not None
            else (env_dict.get("SENSEVOICE_CONCURRENCY") or "3")
        )
    except ValueError:
        concurrency = 3

    try:
        timeout_seconds = float(env_dict.get("SENSEVOICE_TIMEOUT_SECONDS") or "120")
    except ValueError:
        timeout_seconds = 120.0

    cookies_browser = (
        cli_cookies_browser
        if cli_cookies_browser is not None
        else env_dict.get("VIDEO_COOKIES_BROWSER", "")
    )
    cookies_file = (
        cli_cookies_file
        if cli_cookies_file is not None
        else env_dict.get("VIDEO_COOKIES_FILE", "")
    )
    ffmpeg_path_override = env_dict.get("FFMPEG_PATH", "")

    errors: list[str] = []
    if not api_url:
        errors.append("缺少 SENSEVOICE_API_URL（云端 SenseVoiceSmall 接口地址）")
    elif not re.match(r"^https?://", api_url, re.IGNORECASE):
        errors.append(f"SENSEVOICE_API_URL 格式不合法（需以 http:// 或 https:// 开头）: {api_url}")

    if api_key.lower() in PLACEHOLDER_KEYS:
        errors.append(
            "缺少有效的 SENSEVOICE_API_KEY（云端密钥；若为自建免鉴权接口请显式填写 EMPTY）"
        )

    if api_format not in {"openai", "funasr"}:
        errors.append(f"SENSEVOICE_API_FORMAT 仅支持 'openai' 或 'funasr'，当前为: {api_format}")

    if errors:
        return None, env_path, errors

    cfg = CloudConfig(
        api_url=api_url,
        api_key=api_key,
        api_format=api_format,
        model=model,
        language=language,
        concurrency=max(1, min(concurrency, 16)),
        segment_seconds=max(30, segment_seconds),
        timeout_seconds=max(15.0, timeout_seconds),
        cookies_browser=cookies_browser,
        cookies_file=cookies_file,
        ffmpeg_path_override=ffmpeg_path_override,
        env_file_path=str(env_path),
    )
    return cfg, env_path, []


def resolve_ffmpeg(ffmpeg_override: str = "") -> tuple[str, str]:
    """
    独立 FFmpeg 查找优先级:
    1. 当前 Skill `.env` 中配置的 FFMPEG_PATH（支持相对当前 Skill 目录的路径）
    2. 当前 Skill 内置便携二进制 (<skill_dir>/bin/ffmpeg[.exe])
    3. 当前环境预置的 imageio-ffmpeg 静态二进制（随 uv 独立环境自动预置，优先于外部全局 PATH 以保证一致性）
    4. 系统 PATH 中的 ffmpeg 兜底
    """
    skill_dir = get_skill_dir()

    if ffmpeg_override:
        candidate = Path(ffmpeg_override).expanduser()
        if not candidate.is_absolute():
            candidate = (skill_dir / candidate).resolve()
        if candidate.is_file():
            return str(candidate), "skill:.env(FFMPEG_PATH)"

    skill_bin = skill_dir / "bin"
    for exe_name in ("ffmpeg.exe", "ffmpeg"):
        bundled = skill_bin / exe_name
        if bundled.is_file():
            return str(bundled.resolve()), "skill:bin"

    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe(), "preset:imageio-ffmpeg"
    except Exception:
        pass

    sys_ffmpeg = shutil.which("ffmpeg")
    if sys_ffmpeg:
        return sys_ffmpeg, "system:PATH"

    raise RuntimeError("未能找到可用的 FFmpeg（imageio-ffmpeg 与系统 PATH 均不可用）。")


def extract_source_input(raw_source: str) -> tuple[str, bool]:
    text = raw_source.strip()
    local_candidate = Path(text).expanduser()
    if not re.match(r"^https?://", text, re.IGNORECASE) and local_candidate.exists():
        return str(local_candidate.resolve()), False

    match = URL_EXTRACT_PATTERN.search(text)
    if match:
        url = match.group(0).rstrip(".,;!?，。；！？)）】>\"'")
        return url, True

    if local_candidate.exists():
        return str(local_candidate.resolve()), False

    raise ValueError(
        f"无法识别视频输入源（既不是可访问的本地文件，也未检测到 http/https 链接）: {raw_source}"
    )


def sanitize_filename(name: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\r\n\t]+', "_", name)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ._")
    return cleaned[:80] if cleaned else "video"


def unique_target_path(directory: Path, stem: str, suffix: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    candidate = directory / f"{stem}{suffix}"
    if not candidate.exists():
        return candidate
    idx = 1
    while True:
        candidate = directory / f"{stem}_{idx}{suffix}"
        if not candidate.exists():
            return candidate
        idx += 1


DOUYIN_MOBILE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_2 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) EdgiOS/121.0.2277.107 "
    "Version/17.0 Mobile/15E148 Safari/604.1"
)


def _try_download_douyin_direct(
    url: str,
    staging_dir: Path,
    keep_video: bool = False,
) -> tuple[Path, str] | None:
    """
    针对抖音分享链接 (v.douyin.com / douyin.com / iesdouyin.com) 的免 Cookie 无水印直连解析下载器。
    - keep_video=False (默认拆音即删): 优先拉取 540p 轻量流，大幅缩短下载耗时
    - keep_video=True (保留视频): 优先拉取无水印高画质原片
    """
    if not re.search(r"(douyin\.com|iesdouyin\.com)", url, re.IGNORECASE):
        return None

    import httpx

    headers = {"User-Agent": DOUYIN_MOBILE_UA}
    with httpx.Client(headers=headers, follow_redirects=True, timeout=30.0) as client:
        resp = client.get(url)
        final_url = str(resp.url)

        m_id = re.search(r"/(?:video|note)/(\d+)", final_url) or re.search(
            r"modal_id=(\d+)", final_url
        )
        if not m_id:
            return None
        video_id = m_id.group(1)

        if "iesdouyin.com/share/video/" in final_url:
            html = resp.text
        else:
            share_resp = client.get(f"https://www.iesdouyin.com/share/video/{video_id}/")
            html = share_resp.text

        m_router = re.search(
            r"window\._ROUTER_DATA\s*=\s*(\{.*?\})\s*</script>", html, re.DOTALL
        )
        if not m_router:
            return None

        router_data = json.loads(m_router.group(1))
        loader_data = router_data.get("loaderData", {})
        item: dict[str, Any] | None = None
        for val in loader_data.values():
            if isinstance(val, dict) and "videoInfoRes" in val:
                items = val["videoInfoRes"].get("item_list") or []
                if items:
                    item = items[0]
                    break

        if not item:
            return None

        raw_desc = (item.get("desc") or "").strip()
        clean_title = sanitize_filename(raw_desc.split("#")[0].strip() or raw_desc or f"douyin_{video_id}")

        video_info = item.get("video") or {}
        play_addr = video_info.get("play_addr") or {}
        url_list = play_addr.get("url_list") or []
        uri = play_addr.get("uri") or ""

        candidate_urls: list[str] = []
        if not keep_video and uri:
            # 不保留视频时优先拉取轻量码率流，提速下载
            candidate_urls.append(f"https://aweme.snssdk.com/aweme/v1/play/?video_id={uri}&ratio=540p&line=0")
        for u in url_list:
            if isinstance(u, str) and u:
                candidate_urls.append(u.replace("playwm", "play"))
        if keep_video and uri:
            candidate_urls.append(f"https://aweme.snssdk.com/aweme/v1/play/?video_id={uri}&ratio=1080p&line=0")

        if not candidate_urls:
            return None

        out_file = staging_dir / "source.mp4"
        for play_url in candidate_urls:
            with client.stream("GET", play_url) as video_stream:
                if video_stream.status_code >= 400:
                    continue
                with out_file.open("wb") as f:
                    for chunk in video_stream.iter_bytes(chunk_size=262144):
                        f.write(chunk)
            if out_file.is_file() and out_file.stat().st_size > 1024:
                return out_file, clean_title

    return None


def _ydl_download_once(
    url: str,
    staging_dir: Path,
    ffmpeg_path: str,
    cookies_browser: str = "",
    cookies_file: str = "",
    keep_video: bool = False,
) -> tuple[Path, str]:
    import yt_dlp

    out_tmpl = str(staging_dir / "source.%(ext)s")
    # 默认不保留视频时优先拉取纯音频流或轻量流以极速完成；需要保留视频时拉取最佳 MP4 视频流
    fmt = (
        "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/bestvideo+bestaudio/best"
        if keep_video
        else "bestaudio/best[height<=480]/best"
    )
    ydl_opts: dict[str, Any] = {
        "format": fmt,
        "outtmpl": out_tmpl,
        "ffmpeg_location": ffmpeg_path,
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
    }
    if keep_video:
        ydl_opts["merge_output_format"] = "mp4"
    if cookies_file:
        cookie_path = Path(cookies_file).expanduser()
        if not cookie_path.is_absolute():
            cookie_path = (get_skill_dir() / cookie_path).resolve()
        if not cookie_path.is_file():
            raise FileNotFoundError(f"指定的 Cookie 文件不存在: {cookie_path}")
        ydl_opts["cookiefile"] = str(cookie_path)
    elif cookies_browser:
        ydl_opts["cookiesfrombrowser"] = (cookies_browser,)

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=True)
        title = sanitize_filename((info or {}).get("title") or "video")
        candidates = [
            p
            for p in sorted(staging_dir.glob("source.*"))
            if not p.name.endswith((".part", ".ytdl"))
        ]
        if not candidates:
            prepared = Path(ydl.prepare_filename(info))
            if prepared.exists():
                candidates = [prepared]
        if not candidates:
            raise FileNotFoundError("视频下载完成但未在临时目录找到媒体文件。")
        return candidates[0], title


def acquire_media(
    raw_source: str,
    video_dir: Path,
    ffmpeg_path: str,
    keep_video: bool = False,
    cookies_browser: str = "",
    cookies_file: str = "",
    auto_cookie_fallback: bool = True,
) -> tuple[Path, bool, str, str]:
    """
    下载视频到对应文件夹 <项目根目录>/视频内容/视频/。
    返回: (视频文件路径, 是否为本次新下载/复制的可删文件, 标题, 规范化输入源)
    - 若输入原本就是用户电脑上其他位置的本地文件且未开启 keep_video，直接读取原文件且标记不可删(False)，防止误删用户本地原片。
    """
    source, is_url = extract_source_input(raw_source)
    video_dir.mkdir(parents=True, exist_ok=True)

    if not is_url:
        src_path = Path(source)
        title = sanitize_filename(src_path.stem)
        if not keep_video:
            return src_path, False, title, source
        if src_path.parent.resolve() == video_dir.resolve():
            return src_path, False, title, source
        dst_path = unique_target_path(video_dir, title, src_path.suffix or ".mp4")
        shutil.copy2(src_path, dst_path)
        return dst_path, False, title, source

    with tempfile.TemporaryDirectory(prefix=".dl_", dir=str(video_dir)) as tmp_str:
        staging_dir = Path(tmp_str)

        # 优先尝试抖音移动端免 Cookie 无水印直连通道
        try:
            douyin_res = _try_download_douyin_direct(source, staging_dir, keep_video=keep_video)
            if douyin_res is not None:
                downloaded_file, title = douyin_res
                final_video_path = unique_target_path(video_dir, title, downloaded_file.suffix or ".mp4")
                shutil.move(str(downloaded_file), str(final_video_path))
                return final_video_path, True, title, source
        except Exception as dy_exc:
            log(f"  [提示] 抖音免 Cookie 直连解析未命中 ({dy_exc})，回退至通用 yt-dlp 下载引擎...")

        attempts: list[tuple[str, str]] = []
        if cookies_file:
            attempts.append(("", cookies_file))
        elif cookies_browser:
            attempts.append((cookies_browser, ""))
        else:
            attempts.append(("", ""))
            if auto_cookie_fallback:
                attempts.extend([("edge", ""), ("chrome", "")])

        primary_err: Exception | None = None
        last_err: Exception | None = None
        for idx, (browser, cfile) in enumerate(attempts):
            for leftover in staging_dir.glob("source.*"):
                leftover.unlink(missing_ok=True)

            if idx > 0:
                log(f"  [重试] 检测到平台拦截/鉴权限制，自动尝试读取本地 {browser} 浏览器 Cookie...")

            try:
                downloaded_file, title = _ydl_download_once(
                    url=source,
                    staging_dir=staging_dir,
                    ffmpeg_path=ffmpeg_path,
                    cookies_browser=browser,
                    cookies_file=cfile,
                    keep_video=keep_video,
                )
                suffix = downloaded_file.suffix or ".mp4"
                final_video_path = unique_target_path(video_dir, title, suffix)
                shutil.move(str(downloaded_file), str(final_video_path))
                return final_video_path, True, title, source
            except Exception as exc:
                if primary_err is None:
                    primary_err = exc
                last_err = exc
                err_msg = str(exc)
                if "Could not copy" in err_msg and "cookie" in err_msg.lower():
                    log(
                        f"  [提示] {browser or '浏览器'} Cookie 数据库正被浏览器进程锁定。"
                        "可先关闭该浏览器窗口重试，或使用导出 cookies.txt (--cookies-file) 方式。"
                    )
                continue

    hint = (
        "视频下载失败。若为小红书/抖音/B站受限链接，Windows 下现代 Edge/Chrome 运行时会锁定或加密 Cookie，"
        "建议先关闭浏览器后加 `--cookies-from-browser edge`，或使用浏览器插件导出 `cookies.txt` 后通过 `--cookies-file cookies.txt` 传入。"
    )
    raise RuntimeError(f"{hint}\n初始错误: {primary_err}\n最终错误: {last_err}") from last_err


def extract_and_split_audio(
    video_path: Path,
    chunks_dir: Path,
    ffmpeg_path: str,
    segment_seconds: int = 300,
) -> list[Path]:
    chunks_dir.mkdir(parents=True, exist_ok=True)

    mp3_pattern = str(chunks_dir / "chunk_%03d.mp3")
    cmd_mp3 = [
        ffmpeg_path,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(video_path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-c:a",
        "libmp3lame",
        "-b:a",
        "64k",
        "-f",
        "segment",
        "-segment_time",
        str(segment_seconds),
        "-reset_timestamps",
        "1",
        mp3_pattern,
    ]

    proc = subprocess.run(cmd_mp3, capture_output=True, text=True, encoding="utf-8", errors="replace")
    chunks = sorted(chunks_dir.glob("chunk_*.mp3"))
    if proc.returncode == 0 and chunks:
        return chunks

    for f in chunks_dir.glob("chunk_*"):
        f.unlink(missing_ok=True)

    wav_pattern = str(chunks_dir / "chunk_%03d.wav")
    cmd_wav = [
        ffmpeg_path,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(video_path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-c:a",
        "pcm_s16le",
        "-f",
        "segment",
        "-segment_time",
        str(segment_seconds),
        "-reset_timestamps",
        "1",
        wav_pattern,
    ]
    proc_wav = subprocess.run(cmd_wav, capture_output=True, text=True, encoding="utf-8", errors="replace")
    chunks_wav = sorted(chunks_dir.glob("chunk_*.wav"))
    if proc_wav.returncode != 0 or not chunks_wav:
        raise RuntimeError(
            f"FFmpeg 提取或切分音频失败 (请确认视频中包含有效音轨)。\n错误信息: {proc_wav.stderr.strip() or proc.stderr.strip()}"
        )
    return chunks_wav


def clean_sensevoice_text(raw_text: str, keep_tags: bool = False) -> str:
    text = raw_text.strip()
    if not keep_tags:
        text = SENSEVOICE_TAG_PATTERN.sub("", text)
        text = SENSEVOICE_EMOJI_PATTERN.sub("", text)
        text = re.sub(r"。{2,}", "。", text)
    lines = [re.sub(r"[ \t]{2,}", " ", line).strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line).strip()


def _parse_cloud_response(resp_text: str, resp_json: Any) -> str:
    if isinstance(resp_json, dict):
        if "text" in resp_json and isinstance(resp_json["text"], str):
            return resp_json["text"]
        if "result" in resp_json:
            res = resp_json["result"]
            if isinstance(res, str):
                return res
            if isinstance(res, list):
                parts = []
                for item in res:
                    if isinstance(item, dict) and isinstance(item.get("text"), str):
                        parts.append(item["text"])
                    elif isinstance(item, str):
                        parts.append(item)
                return "\n".join(parts)
        if "data" in resp_json and isinstance(resp_json["data"], dict):
            if isinstance(resp_json["data"].get("text"), str):
                return resp_json["data"]["text"]
    return resp_text.strip()


def transcribe_single_chunk(
    index: int,
    total: int,
    chunk_path: Path,
    cfg: CloudConfig,
    keep_tags: bool = False,
    max_retries: int = 3,
) -> tuple[int, str]:
    import httpx

    mime_type = mimetypes.guess_type(chunk_path.name)[0] or "audio/mpeg"
    audio_bytes = chunk_path.read_bytes()

    headers: dict[str, str] = {}
    if cfg.api_key.upper() not in {"EMPTY", "NONE"}:
        headers["Authorization"] = f"Bearer {cfg.api_key}"

    is_local_endpoint = bool(
        re.match(r"^https?://(127\.0\.0\.1|localhost)(:\d+)?(/|$)", cfg.api_url, re.IGNORECASE)
    )

    last_exc: Exception | None = None
    for attempt in range(1, max_retries + 1):
        try:
            if cfg.api_format == "funasr":
                files = {"files": (chunk_path.name, audio_bytes, mime_type)}
                data = {"keys": chunk_path.stem, "lang": cfg.language or "auto"}
            else:
                files = {"file": (chunk_path.name, audio_bytes, mime_type)}
                data = {"model": cfg.model}
                if cfg.language and cfg.language.lower() != "auto":
                    data["language"] = cfg.language

            with httpx.Client(
                timeout=cfg.timeout_seconds,
                follow_redirects=True,
                trust_env=not is_local_endpoint,
            ) as client:
                resp = client.post(cfg.api_url, headers=headers, data=data, files=files)

            if resp.status_code in {429, 500, 502, 503, 504} and attempt < max_retries:
                wait_s = 1.5 * (2 ** (attempt - 1))
                log(
                    f"  [分段 {index + 1}/{total}] 云端返回 HTTP {resp.status_code}，"
                    f"{wait_s:.1f}s 后进行第 {attempt + 1} 次重试..."
                )
                time.sleep(wait_s)
                continue

            if resp.status_code >= 400:
                detail = resp.text[:400].strip()
                raise RuntimeError(
                    f"云端 SenseVoiceSmall 请求失败 (HTTP {resp.status_code}): {detail}"
                )

            try:
                payload = resp.json()
            except ValueError:
                payload = None

            raw_copy = _parse_cloud_response(resp.text, payload)
            cleaned = clean_sensevoice_text(raw_copy, keep_tags=keep_tags)
            log(f"  [分段 {index + 1}/{total}] 转写完成 ({len(cleaned)} 字)")
            return index, cleaned

        except (httpx.TimeoutException, httpx.NetworkError) as exc:
            last_exc = exc
            if attempt < max_retries:
                wait_s = 1.5 * (2 ** (attempt - 1))
                log(
                    f"  [分段 {index + 1}/{total}] 网络超时/波动 ({exc})，"
                    f"{wait_s:.1f}s 后第 {attempt + 1} 次重试..."
                )
                time.sleep(wait_s)
                continue
            break
        except Exception as exc:
            last_exc = exc
            break

    raise RuntimeError(f"分段 {index + 1}/{total} ({chunk_path.name}) 转写失败: {last_exc}") from last_exc


def transcribe_chunks_concurrently(
    chunks: list[Path],
    cfg: CloudConfig,
    keep_tags: bool = False,
) -> str:
    total = len(chunks)
    if total == 1:
        _, text = transcribe_single_chunk(0, 1, chunks[0], cfg, keep_tags=keep_tags)
        return text

    workers = min(cfg.concurrency, total)
    log(f"  共切分为 {total} 个音频片段，启动 {workers} 路并发请求云端 SenseVoiceSmall...")

    results: dict[int, str] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {
            pool.submit(
                transcribe_single_chunk,
                idx,
                total,
                chunk_path,
                cfg,
                keep_tags,
            ): idx
            for idx, chunk_path in enumerate(chunks)
        }
        for future in concurrent.futures.as_completed(futures):
            idx, text = future.result()
            results[idx] = text

    ordered_texts = [results[i] for i in range(total) if results.get(i)]
    return "\n\n".join(ordered_texts).strip()


def run_pipeline(
    source: str,
    project_root: Path | None = None,
    keep_video: bool = False,
    save_txt: bool = False,
    env_file: str | None = None,
    segment_seconds: int | None = None,
    concurrency: int | None = None,
    cookies_browser: str | None = None,
    cookies_file: str | None = None,
    auto_cookie_fallback: bool = True,
    language: str | None = None,
    keep_tags: bool = False,
) -> PipelineResult:
    t0 = time.perf_counter()
    skill_dir = get_skill_dir()
    skill_name = skill_dir.name
    resolved_root = resolve_project_root(str(project_root) if project_root else None)

    cfg, env_path, errors = load_isolated_skill_config(
        explicit_env_file=env_file,
        cli_segment_seconds=segment_seconds,
        cli_concurrency=concurrency,
        cli_cookies_browser=cookies_browser,
        cli_cookies_file=cookies_file,
        cli_language=language,
    )
    if errors or cfg is None:
        err_lines = "\n".join(f"  - {e}" for e in errors)
        raise PermissionError(
            f"Skill [{skill_name}] 专属云端配置未就绪:\n"
            f"{err_lines}\n\n"
            f"请编辑该 Skill 独立配置文件 `{env_path}`（可复制自 `{skill_dir / '.env.example'}`）:\n"
            "  SENSEVOICE_API_URL=https://api.siliconflow.cn/v1/audio/transcriptions\n"
            "  SENSEVOICE_API_KEY=你的云端密钥\n"
            "  SENSEVOICE_MODEL=FunAudioLLM/SenseVoiceSmall"
        )

    ffmpeg_path, ffmpeg_source = resolve_ffmpeg(cfg.ffmpeg_path_override)
    log(
        f"[1/4] Skill: {skill_name} | 配置文件: {cfg.env_file_path} | "
        f"项目根目录: {resolved_root} | FFmpeg: {ffmpeg_source}"
    )

    video_dir = resolved_root / "视频内容" / "视频"
    kept_video_path: Path | None = None

    t_dl0 = time.perf_counter()
    log(f"[2/4] 正在下载视频至对应目录: {video_dir} ...")
    downloaded_path, can_delete_downloaded, title, normalized_source = acquire_media(
        raw_source=source,
        video_dir=video_dir,
        ffmpeg_path=ffmpeg_path,
        keep_video=keep_video,
        cookies_browser=cfg.cookies_browser,
        cookies_file=cfg.cookies_file,
        auto_cookie_fallback=auto_cookie_fallback,
    )
    dl_s = round(time.perf_counter() - t_dl0, 2)
    log(f"  下载完成 ({dl_s}s): {downloaded_path}")

    with tempfile.TemporaryDirectory(prefix="sv_chunks_") as tmp_chunks_str:
        chunks_dir = Path(tmp_chunks_str)
        try:
            t_ff0 = time.perf_counter()
            log(f"[3/4] 正在通过预置 FFmpeg 提取音频并按 {cfg.segment_seconds} 秒自动切片...")
            chunks = extract_and_split_audio(
                video_path=downloaded_path,
                chunks_dir=chunks_dir,
                ffmpeg_path=ffmpeg_path,
                segment_seconds=cfg.segment_seconds,
            )
            ff_s = round(time.perf_counter() - t_ff0, 2)
        finally:
            # 下载完提取音频后：按用户选择决定是否删除视频（默认立即删除）
            if not keep_video and can_delete_downloaded:
                downloaded_path.unlink(missing_ok=True)
                log(f"  已按默认策略删除已拆音的视频文件: {downloaded_path.name}")
            elif keep_video:
                kept_video_path = downloaded_path
                log(f"  已按用户选择保留视频文件: {kept_video_path}")

        t_asr0 = time.perf_counter()
        log(f"[4/4] 正在请求云端 SenseVoiceSmall ({cfg.model}) 提取文案...")
        transcript = transcribe_chunks_concurrently(
            chunks=chunks,
            cfg=cfg,
            keep_tags=keep_tags,
        )
        asr_s = round(time.perf_counter() - t_asr0, 2)
        chunks_count = len(chunks)

    # 退出 TemporaryDirectory 后，临时下载的视频与音频切片均已自动彻底删除
    txt_path_str: str | None = None
    if save_txt:
        copy_dir = resolved_root / "视频内容" / "文案"
        txt_file = unique_target_path(copy_dir, title, ".txt")
        txt_file.write_text(transcript + "\n", encoding="utf-8")
        txt_path_str = str(txt_file)
        log(f"  文案已保存至: {txt_file}")

    elapsed = round(time.perf_counter() - t0, 2)
    log(
        f"[完成] 总耗时 {elapsed}s (下载 {dl_s}s | 拆音 {ff_s}s | 转写 {asr_s}s) | "
        f"分段数: {chunks_count} | 视频保留: {'是' if kept_video_path else '否(已自动清理)'}"
    )

    return PipelineResult(
        skill_name=skill_name,
        title=title,
        source=normalized_source,
        project_root=str(resolved_root),
        video_kept=kept_video_path is not None,
        video_path=str(kept_video_path) if kept_video_path else None,
        txt_path=txt_path_str,
        chunks_count=chunks_count,
        elapsed_seconds=elapsed,
        transcript=transcript,
    )


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="独立自包含视频转文案流水线 (下载视频 -> 预置FFmpeg拆音切片 -> 云端SenseVoiceSmall并发转写)"
    )
    parser.add_argument(
        "source",
        nargs="?",
        help="视频链接（支持直接粘贴带口令的分享文本）或本地视频路径",
    )
    parser.add_argument(
        "--project-root",
        default=None,
        help="当前业务项目根目录（保留视频或保存 txt 时，产物存入 <project-root>/视频内容/）",
    )
    parser.add_argument(
        "--keep-video",
        action="store_true",
        help="可选：保留下载的视频文件至 <project-root>/视频内容/视频/（默认不保留，拆音转写后自动删除）",
    )
    parser.add_argument(
        "--save-txt",
        action="store_true",
        help="可选：将生成的文案以 .txt 保存到 <project-root>/视频内容/文案/ 目录下",
    )
    parser.add_argument(
        "--cookies-from-browser",
        default=None,
        help="从本地浏览器读取 Cookie 突破平台登录/风控限制（如 edge, chrome）",
    )
    parser.add_argument(
        "--cookies-file",
        default=None,
        help="通过 cookies.txt 文件传入平台 Cookie",
    )
    parser.add_argument(
        "--no-auto-cookies",
        action="store_true",
        help="禁用无 Cookie 下载失败后自动尝试 Edge/Chrome Cookie 的兜底策略",
    )
    parser.add_argument(
        "--segment-seconds",
        type=int,
        default=None,
        help="长视频自动切分单段秒数（默认 300 秒 = 5 分钟）",
    )
    parser.add_argument(
        "--concurrency",
        type=int,
        default=None,
        help="分段上传云端并发请求数（默认 3）",
    )
    parser.add_argument(
        "--language",
        default=None,
        help="识别语言（默认 auto，可选 zh / en / yue / ja / ko）",
    )
    parser.add_argument(
        "--keep-tags",
        action="store_true",
        help="保留 SenseVoice 原始情感/事件标签（默认自动清洗为纯文本）",
    )
    parser.add_argument(
        "--env-file",
        default=None,
        help="显式指定当前调用使用的 .env 配置文件路径（默认固定读取本 Skill 目录下的 .env）",
    )
    parser.add_argument(
        "--check-config",
        action="store_true",
        help="仅检查当前 Skill 自身的 .env 配置与预置 FFmpeg 状态",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="以结构化 JSON 输出结果",
    )
    return parser


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")

    parser = build_arg_parser()
    args = parser.parse_args()

    skill_dir = get_skill_dir()
    project_root = resolve_project_root(args.project_root)

    if args.check_config:
        cfg, env_path, errors = load_isolated_skill_config(explicit_env_file=args.env_file)
        ffmpeg_path, ffmpeg_source = resolve_ffmpeg(cfg.ffmpeg_path_override if cfg else "")
        status = {
            "ready": len(errors) == 0 and cfg is not None,
            "skill_name": skill_dir.name,
            "skill_dir": str(skill_dir),
            "isolated_env_file": str(env_path),
            "project_root": str(project_root),
            "video_output_dir": str(project_root / "视频内容" / "视频"),
            "copy_output_dir": str(project_root / "视频内容" / "文案"),
            "ffmpeg_path": ffmpeg_path,
            "ffmpeg_source": ffmpeg_source,
            "api_url": cfg.api_url if cfg else None,
            "api_format": cfg.api_format if cfg else None,
            "model": cfg.model if cfg else None,
            "errors": errors,
        }
        print(json.dumps(status, ensure_ascii=False, indent=2))
        return EXIT_OK if status["ready"] else EXIT_CONFIG_MISSING

    if not args.source:
        parser.error("请提供视频链接或本地视频文件路径（或使用 --check-config 检查配置）。")

    try:
        result = run_pipeline(
            source=args.source,
            project_root=project_root,
            keep_video=args.keep_video,
            save_txt=args.save_txt,
            env_file=args.env_file,
            segment_seconds=args.segment_seconds,
            concurrency=args.concurrency,
            cookies_browser=args.cookies_from_browser,
            cookies_file=args.cookies_file,
            auto_cookie_fallback=not args.no_auto_cookies,
            language=args.language,
            keep_tags=args.keep_tags,
        )
    except PermissionError as exc:
        if args.json:
            print(json.dumps({"ok": False, "code": "CONFIG_MISSING", "error": str(exc)}, ensure_ascii=False))
        else:
            log(f"[配置未就绪] {exc}")
        return EXIT_CONFIG_MISSING
    except Exception as exc:
        if args.json:
            print(json.dumps({"ok": False, "code": "RUNTIME_ERROR", "error": str(exc)}, ensure_ascii=False))
        else:
            log(f"[执行失败] {exc}")
        return EXIT_RUNTIME_ERROR

    if args.json:
        payload = {"ok": True, **asdict(result)}
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(result.transcript)

    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
