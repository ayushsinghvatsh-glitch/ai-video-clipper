# AI Video Clipper

Turn long videos into multiple vertical short clips with transcription, highlight suggestions, subtitles, and ZIP export.

## MVP features
- Upload MP4/MOV/MKV/WEBM videos
- Transcribe speech locally with faster-whisper
- Suggest clip moments using speech-density heuristic (not guaranteed viral)
- Render 9:16 clips with FFmpeg
- Burn captions into clips and export SRT files
- Download all outputs as a ZIP

## Requirements
- Python 3.10+
- FFmpeg installed and available on PATH
- Internet for the first Whisper model download

## Quick start (Windows PowerShell)
```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
uvicorn app.main:app --reload
```
Open http://127.0.0.1:8000

## FFmpeg
Install FFmpeg and confirm `ffmpeg -version` works in a new terminal.

## Use
1. Open the web app and upload a video.
2. Choose clip length and number of clips.
3. Start processing and wait for transcription/rendering.
4. Download clips individually or together as ZIP.

## Notes
- Default Whisper model is `base`, a lighter starting point for an 8 GB RAM laptop. The first run downloads the model once.
- This first version ranks moments by transcript/speech density. It does not promise virality. Semantic scoring and face tracking can be added later.
- This is a local development MVP. Before public deployment add authentication, quotas, persistent job storage, rate limits, and private object storage.
- Process only videos you have rights and permission to use.

## API
- `GET /` app UI
- `GET /api/health` health check
- `POST /api/jobs` upload and start processing
- `GET /api/jobs/{job_id}` job status and clips
- `GET /api/jobs/{job_id}/download` download ZIP
- `GET /api/jobs/{job_id}/clips/{clip_name}` one clip or SRT

## Layout
```
app/main.py        FastAPI routes and pipeline
app/video.py       FFmpeg, transcription and subtitle helpers
app/highlights.py  Highlight candidate ranking
app/config.py      Settings and folders
static/            Browser interface
```
