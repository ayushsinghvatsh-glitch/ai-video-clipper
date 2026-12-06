import uuid
import zipfile
from pathlib import Path
from typing import Any
from fastapi import FastAPI, File, Form, HTTPException, UploadFile, BackgroundTasks
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from .config import settings, UPLOAD_DIR, OUTPUT_DIR, STATIC_DIR
from .highlights import suggest_highlights
from .video import probe_duration, transcribe, write_srt, render_vertical_clip, download_youtube_video, validate_youtube_url

app = FastAPI(title="AI Video Clipper", version="0.2.0")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
JOBS: dict[str, dict[str, Any]] = {}
ALLOWED = {".mp4", ".mov", ".mkv", ".webm"}

@app.get("/", response_class=HTMLResponse)
async def home():
    return (STATIC_DIR / "index.html").read_text(encoding="utf-8")

@app.get("/api/health")
async def health():
    return {"ok": True, "service": "AI Video Clipper", "version": "0.2.0"}

async def save_upload(file: UploadFile, target: Path) -> None:
    total = 0
    limit = settings.max_upload_mb * 1024 * 1024
    with target.open("wb") as out:
        while chunk := await file.read(1024 * 1024):
            total += len(chunk)
            if total > limit:
                target.unlink(missing_ok=True)
                raise HTTPException(status_code=413, detail="Video exceeds configured upload limit")
            out.write(chunk)

def process_job(job_id: str, source: Path, clip_length: int, max_clips: int, language: str | None) -> None:
    folder = OUTPUT_DIR / job_id; folder.mkdir(parents=True, exist_ok=True)
    JOBS[job_id]["status"] = "transcribing"
    try:
        duration = probe_duration(source)
        segments, detected = transcribe(source, settings.whisper_model, settings.whisper_device, settings.whisper_compute_type, language)
        JOBS[job_id]["status"] = "selecting_highlights"
        candidates = suggest_highlights(segments, duration, clip_length, max_clips)
        if not candidates: raise RuntimeError("No speech highlights found. Try a video with clear dialogue.")
        rows = []
        for i, c in enumerate(candidates, 1):
            name, srt_name = f"clip_{i:02}.mp4", f"clip_{i:02}.srt"
            srt_path, clip_path = folder / srt_name, folder / name
            write_srt(segments, c.start, c.end, srt_path)
            JOBS[job_id]["status"] = f"rendering_{i}_of_{len(candidates)}"
            render_vertical_clip(source, clip_path, c.start, c.end, srt_path)
            rows.append({"name": name, "subtitle": srt_name, "start": c.start, "end": c.end, "score": c.score, "preview_text": c.text[:240]})
        zip_path = OUTPUT_DIR / f"{job_id}.zip"
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
            for row in rows:
                z.write(folder / row["name"], row["name"]); z.write(folder / row["subtitle"], row["subtitle"])
        JOBS[job_id].update(status="completed", duration=duration, language=detected, clips=rows, zip_url=f"/api/jobs/{job_id}/download")
    except Exception as exc:
        JOBS[job_id].update(status="failed", error=str(exc))
    finally:
        source.unlink(missing_ok=True)

def download_and_process_job(job_id: str, url: str, clip_length: int, max_clips: int, language: str | None) -> None:
    source_base = UPLOAD_DIR / job_id
    try:
        JOBS[job_id]["status"] = "downloading_source"
        source = download_youtube_video(url, source_base, settings.max_upload_mb)
        JOBS[job_id]["source_title"] = source.name
        process_job(job_id, source, clip_length, max_clips, language)
    except Exception as exc:
        JOBS[job_id].update(status="failed", error=str(exc))

def validate_options(clip_length: int, max_clips: int) -> None:
    if not 20 <= clip_length <= 90: raise HTTPException(status_code=400, detail="Clip length must be 20–90 seconds")
    if not 1 <= max_clips <= 20: raise HTTPException(status_code=400, detail="Choose 1–20 clips")

@app.post("/api/jobs")
async def create_job(background_tasks: BackgroundTasks, file: UploadFile = File(...), clip_length: int = Form(45), max_clips: int = Form(8), language: str = Form("")):
    validate_options(clip_length, max_clips)
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in ALLOWED: raise HTTPException(status_code=400, detail="Upload MP4, MOV, MKV, or WEBM")
    job_id = uuid.uuid4().hex; source = UPLOAD_DIR / f"{job_id}{suffix}"
    await save_upload(file, source)
    JOBS[job_id] = {"id": job_id, "status": "queued", "clips": [], "source_type": "upload"}
    background_tasks.add_task(process_job, job_id, source, clip_length, max_clips, language.strip() or None)
    return {"job_id": job_id, "status": "queued"}

@app.post("/api/jobs/from-youtube")
async def create_youtube_job(background_tasks: BackgroundTasks, url: str = Form(...), authorized: bool = Form(False), clip_length: int = Form(45), max_clips: int = Form(8), language: str = Form("")):
    validate_options(clip_length, max_clips)
    if not authorized:
        raise HTTPException(status_code=400, detail="Confirm that you own this video or have permission to download and edit it.")
    try:
        safe_url = validate_youtube_url(url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    job_id = uuid.uuid4().hex
    JOBS[job_id] = {"id": job_id, "status": "queued", "clips": [], "source_type": "youtube"}
    background_tasks.add_task(download_and_process_job, job_id, safe_url, clip_length, max_clips, language.strip() or None)
    return {"job_id": job_id, "status": "queued"}

@app.get("/api/jobs/{job_id}")
async def get_job(job_id: str):
    if job_id not in JOBS: raise HTTPException(status_code=404, detail="Job not found; MVP job state resets on server restart")
    return JOBS[job_id]

@app.get("/api/jobs/{job_id}/download")
async def download_zip(job_id: str):
    path = OUTPUT_DIR / f"{job_id}.zip"
    if not path.exists(): raise HTTPException(status_code=404, detail="ZIP is not ready")
    return FileResponse(path, filename=f"video-clips-{job_id[:8]}.zip")

@app.get("/api/jobs/{job_id}/clips/{clip_name}")
async def download_clip(job_id: str, clip_name: str):
    if Path(clip_name).name != clip_name or not clip_name.endswith((".mp4", ".srt")): raise HTTPException(status_code=400, detail="Invalid filename")
    path = OUTPUT_DIR / job_id / clip_name
    if not path.exists(): raise HTTPException(status_code=404, detail="Clip not found")
    return FileResponse(path, filename=clip_name)
