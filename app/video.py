import subprocess
from pathlib import Path
from typing import Any
from urllib.parse import urlparse, parse_qs
import re

def _run(args: list[str]) -> str:
    proc = subprocess.run(args, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr[-2500:] or "Media command failed")
    return proc.stdout

def validate_youtube_url(url: str) -> str:
    parsed = urlparse(url.strip())
    host = (parsed.hostname or "").lower()
    allowed_hosts = {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"}
    if parsed.scheme != "https" or host not in allowed_hosts:
        raise ValueError("Paste a valid HTTPS YouTube video link.")
    video_id = ""
    if host == "youtu.be":
        video_id = parsed.path.strip("/").split("/")[0]
    elif parsed.path == "/watch":
        video_id = parse_qs(parsed.query).get("v", [""])[0]
    else:
        match = re.match(r"^/(?:shorts|live|embed)/([A-Za-z0-9_-]{11})(?:/|$)", parsed.path)
        if match:
            video_id = match.group(1)
    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
        raise ValueError("Use a single YouTube video URL, not a channel, playlist, or search link.")
    if "list" in parse_qs(parsed.query):
        raise ValueError("Playlist links are not supported. Paste one video's URL.")
    return f"https://www.youtube.com/watch?v={video_id}"

def download_youtube_video(url: str, target: Path, max_upload_mb: int) -> Path:
    from yt_dlp import YoutubeDL
    safe_url = validate_youtube_url(url)
    target.parent.mkdir(parents=True, exist_ok=True)
    max_bytes = max_upload_mb * 1024 * 1024

    def size_guard(data: dict[str, Any]) -> None:
        if data.get("status") == "downloading" and (data.get("downloaded_bytes") or 0) > max_bytes:
            raise RuntimeError(f"Video exceeds the configured {max_upload_mb} MB limit.")

    options = {
        "format": "bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/b",
        "outtmpl": str(target.with_suffix("")) + ".%(ext)s",
        "merge_output_format": "mp4",
        "noplaylist": True,
        "max_filesize": max_bytes,
        "quiet": True,
        "no_warnings": True,
        "progress_hooks": [size_guard],
        "restrictfilenames": True,
    }
    with YoutubeDL(options) as ydl:
        info = ydl.extract_info(safe_url, download=True)
        prepared = Path(ydl.prepare_filename(info))
    possible = [prepared.with_suffix(".mp4"), prepared]
    possible.extend(target.parent.glob(target.stem + ".*"))
    for candidate in possible:
        if candidate.is_file() and candidate.suffix.lower() in {".mp4", ".mkv", ".webm"}:
            if candidate.stat().st_size > max_bytes:
                candidate.unlink(missing_ok=True)
                raise RuntimeError(f"Video exceeds the configured {max_upload_mb} MB limit.")
            return candidate
    raise RuntimeError("YouTube download finished, but the video file could not be located. Try another video.")

def probe_duration(source: Path) -> float:
    out = _run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(source)])
    return float(out.strip())

def transcribe(source: Path, model_name: str, device: str, compute_type: str, language: str | None = None) -> tuple[list[dict[str, Any]], str]:
    from faster_whisper import WhisperModel
    model = WhisperModel(model_name, device=device, compute_type=compute_type)
    segments, info = model.transcribe(str(source), language=language or None, vad_filter=True)
    rows = [{"start": float(s.start), "end": float(s.end), "text": s.text.strip()} for s in segments]
    return rows, (info.language or language or "en")

def _srt_time(seconds: float) -> str:
    ms = int(max(0, seconds) * 1000)
    h, r = divmod(ms, 3_600_000); m, r = divmod(r, 60_000); s, ms = divmod(r, 1000)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"

def write_srt(segments: list[dict[str, Any]], start: float, end: float, path: Path) -> None:
    lines, idx = [], 1
    for seg in segments:
        a, b = float(seg["start"]), float(seg["end"])
        if b <= start or a >= end: continue
        text = str(seg.get("text", "")).replace("-->", "→").strip()
        if not text: continue
        lines += [str(idx), f"{_srt_time(max(0, a-start))} --> {_srt_time(max(0.2, min(end,b)-start))}", text, ""]
        idx += 1
    path.write_text("\n".join(lines), encoding="utf-8")

def render_vertical_clip(source: Path, destination: Path, start: float, end: float, subtitle_path: Path | None = None) -> None:
    vf = "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920"
    if subtitle_path:
        escaped = str(subtitle_path.resolve()).replace("\\", "/").replace(":", "\\:").replace("'", "\\'")
        vf += f",subtitles='{escaped}':force_style='FontName=Arial,FontSize=16,PrimaryColour=&H00FFFFFF,OutlineColour=&H80000000,BorderStyle=1,Outline=2,Shadow=1,Alignment=2,MarginV=100'"
    _run(["ffmpeg", "-y", "-ss", str(start), "-i", str(source), "-t", str(max(1, end-start)), "-vf", vf, "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(destination)])
