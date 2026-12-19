"""FastAPI server serving the NeedleDrop REST/SSE API and static web interface."""

from __future__ import annotations

import asyncio
import json
import shutil
from pathlib import Path
from typing import Any, AsyncIterator

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from needledrop import __version__
from needledrop.downloader import DownloadManager, inspect_url, sanitize_filename
from needledrop.models import (
    DownloadRequest,
    InspectRequest,
    InspectResponse,
    JobStatus,
    UserSettings,
)

ROOT_DIR = Path(__file__).resolve().parent.parent
WEB_DIR = ROOT_DIR / "web"
SETTINGS_FILE = Path.home() / ".needledrop" / "settings.json"

app = FastAPI(
    title="NeedleDrop",
    description="Clean, open-source web UI for lossless Spotify & YouTube music downloads.",
    version=__version__,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)

download_manager = DownloadManager()


def _load_settings() -> UserSettings:
    if SETTINGS_FILE.exists():
        try:
            data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
            return UserSettings.model_validate(data)
        except (OSError, ValueError):
            pass
    return UserSettings()


def _save_settings(settings: UserSettings) -> None:
    SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS_FILE.write_text(
        json.dumps(settings.model_dump(mode="json"), indent=2),
        encoding="utf-8",
    )


_current_settings: UserSettings = _load_settings()


def _detect_spotdl_version() -> str:
    try:
        from spotdl._version import __version__ as spotdl_ver

        return str(spotdl_ver)
    except Exception:  # noqa: BLE001
        return "unavailable"


def _module_available(name: str) -> bool:
    try:
        __import__(name)
        return True
    except ImportError:
        return False


@app.get("/api/health")
async def health() -> dict[str, Any]:
    """Return engine availability and versions."""
    return {
        "status": "ok",
        "version": __version__,
        "spotdl_version": _detect_spotdl_version(),
        "ffmpeg_available": shutil.which("ffmpeg") is not None,
        "yt_dlp_available": _module_available("yt_dlp"),
    }


@app.post("/api/inspect", response_model=InspectResponse)
async def inspect_endpoint(payload: InspectRequest) -> InspectResponse:
    """Inspect a Spotify or YouTube link and return full normalized metadata."""
    cleaned = payload.url.strip()
    if not cleaned:
        raise HTTPException(status_code=400, detail="Please provide a Spotify or YouTube URL.")
    try:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, inspect_url, cleaned)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            status_code=502,
            detail=f"Could not inspect that link: {exc}",
        ) from exc


@app.post("/api/download", response_model=JobStatus)
async def download_endpoint(payload: DownloadRequest) -> JobStatus:
    """Queue a single or batch lossless download job."""
    if not payload.tracks:
        raise HTTPException(status_code=400, detail="Select at least one track to download.")
    return download_manager.enqueue(payload)


@app.get("/api/jobs/{job_id}", response_model=JobStatus)
async def job_status_endpoint(job_id: str) -> JobStatus:
    """Get the current snapshot of a download job."""
    job = download_manager.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found.")
    return job


@app.get("/api/jobs/{job_id}/events")
async def job_events_endpoint(job_id: str) -> StreamingResponse:
    """Stream Server-Sent Events with live download progress."""
    if download_manager.get_job(job_id) is None:
        raise HTTPException(status_code=404, detail="Job not found.")

    async def event_stream() -> AsyncIterator[str]:
        last_payload = ""
        while True:
            job = download_manager.get_job(job_id)
            if job is None:
                break
            data = job.model_dump_json()
            if data != last_payload:
                yield f"data: {data}\n\n"
                last_payload = data
            if job.status in {"completed", "error"}:
                break
            await asyncio.sleep(0.35)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.get("/api/files/{job_id}")
async def download_file_endpoint(job_id: str) -> FileResponse:
    """Serve the completed audio file or zip archive."""
    path = download_manager.get_file(job_id)
    if path is None:
        raise HTTPException(status_code=404, detail="Downloaded file is not available.")
    safe_name = sanitize_filename(path.stem, fallback="needledrop_track") + path.suffix
    return FileResponse(
        path=str(path),
        filename=safe_name,
        media_type="application/octet-stream",
    )


@app.get("/api/settings", response_model=UserSettings)
async def get_settings() -> UserSettings:
    """Return current user preferences."""
    return _current_settings


@app.post("/api/settings", response_model=UserSettings)
async def update_settings(payload: UserSettings) -> UserSettings:
    """Update and persist user preferences."""
    global _current_settings
    _current_settings = payload
    try:
        _save_settings(payload)
    except OSError:
        pass
    return _current_settings


# Static web assets
if (WEB_DIR / "assets").exists():
    app.mount("/assets", StaticFiles(directory=str(WEB_DIR / "assets")), name="assets")
if WEB_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")


@app.get("/", include_in_schema=False)
async def serve_index() -> FileResponse:
    """Serve the single-page NeedleDrop web interface."""
    index_path = WEB_DIR / "index.html"
    if not index_path.exists():
        raise HTTPException(status_code=404, detail="Web UI assets not found.")
    return FileResponse(str(index_path))
