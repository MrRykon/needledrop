"""FastAPI server serving the NeedleDrop REST/SSE API, icons, and static web interface."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any, AsyncIterator

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from needledrop import __version__
from needledrop.config.paths import get_app_paths, migrate_legacy_file
from needledrop.downloader import (
    DownloadManager,
    clean_temporary_cache,
    clear_history,
    default_library_dir,
    delete_history_entry,
    fetch_lyrics_preview,
    get_cache_status,
    inspect_url,
    load_history,
    read_embedded_cover,
    read_embedded_tags,
    resolve_ffmpeg_path,
    sanitize_filename,
)
from needledrop.library import (
    AUDIO_EXTENSIONS,
    _safe_resolve_inside,
    convert_library_tracks,
    create_folder_and_populate,
    delete_empty_folder,
    delete_folder_rule,
    delete_library_tracks,
    export_folder_m3u,
    find_duplicate_tracks,
    organize_library,
    rename_library_folder,
    scan_library,
    sync_folder_rule,
    transfer_tracks,
    update_library_track_tags,
)
from needledrop.metadata import PicardMetadataEnricher, find_picard_binary
from needledrop.models import (
    AudioTagsResponse,
    BatchInspectRequest,
    BatchInspectResponse,
    CacheMaintenanceResponse,
    ConvertTracksRequest,
    ConvertTracksResponse,
    CreateFolderRequest,
    DeleteFolderRequest,
    DeleteTracksRequest,
    DownloadRequest,
    DuplicatesScanResponse,
    EnrichMetadataResponse,
    FolderLibraryResponse,
    FolderOperationResponse,
    HistoryEntry,
    InspectRequest,
    InspectResponse,
    JobStatus,
    LyricsRequest,
    LyricsResponse,
    OrganizeLibraryRequest,
    ProviderCapabilities,
    RenameFolderRequest,
    StemEngineStatus,
    StemExportRequest,
    StemExportResponse,
    StemJobStatus,
    StemProject,
    StemSeparateRequest,
    TrackMetadata,
    TransferTracksRequest,
    UpdateFileTagsRequest,
    UserSettings,
)
from needledrop.providers.registry import create_default_registry
from needledrop.stems import StemManager

ROOT_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
WEB_DIR = ROOT_DIR / "web"
ICONS_DIR = ROOT_DIR / "packaging" / "icons"
_LEGACY_SETTINGS_FILE = Path.home() / ".needledrop" / "settings.json"
SETTINGS_FILE = get_app_paths().settings_file
migrate_legacy_file(_LEGACY_SETTINGS_FILE, SETTINGS_FILE)

app = FastAPI(
    title="NeedleDrop",
    description="Clean, open-source desktop & web app for lossless Spotify & YouTube music downloads.",
    version=__version__,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[],
    allow_origin_regex=r"^https?://(127\.0\.0\.1|localhost)(:\d+)?$",
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["*"],
)


def _load_settings() -> UserSettings:
    if SETTINGS_FILE.exists():
        try:
            data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
            return UserSettings.model_validate(data)
        except (OSError, ValueError):
            pass
    return UserSettings(download_dir=str(default_library_dir()))


def _save_settings(settings: UserSettings) -> None:
    SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS_FILE.write_text(
        json.dumps(settings.model_dump(mode="json"), indent=2),
        encoding="utf-8",
    )


_current_settings: UserSettings = _load_settings()
download_manager = DownloadManager(
    base_dir=Path(_current_settings.download_dir).expanduser()
    if _current_settings.download_dir
    else default_library_dir()
)
stem_manager = StemManager()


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
    """Return bundled prerequisite status, engine versions, and desktop mode flag."""
    ffmpeg_path, ffmpeg_source = resolve_ffmpeg_path()
    return {
        "status": "ok",
        "version": __version__,
        "spotdl_version": _detect_spotdl_version(),
        "ffmpeg_available": ffmpeg_path is not None,
        "ffmpeg_source": ffmpeg_source,
        "ffmpeg_path": ffmpeg_path,
        "yt_dlp_available": _module_available("yt_dlp"),
        "mutagen_available": _module_available("mutagen"),
        "picard_available": find_picard_binary() is not None,
        "download_dir": str(download_manager.base_dir),
        "desktop_mode": os.environ.get("NEEDLEDROP_DESKTOP_MODE") == "1",
    }


@app.get("/api/providers", response_model=list[ProviderCapabilities])
async def providers_endpoint() -> list[ProviderCapabilities]:
    """Return declared capabilities and auth requirements for all registered providers."""
    return create_default_registry().list_capabilities()


@app.post("/api/metadata/enrich", response_model=EnrichMetadataResponse)
async def enrich_metadata_endpoint(payload: TrackMetadata) -> EnrichMetadataResponse:
    """Enrich track metadata via MusicBrainz WS/2 using Picard tag conventions."""
    loop = asyncio.get_running_loop()
    enricher = PicardMetadataEnricher()
    return await loop.run_in_executor(None, enricher.enrich, payload)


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


@app.post("/api/inspect/batch", response_model=BatchInspectResponse)
async def inspect_batch_endpoint(payload: BatchInspectRequest) -> BatchInspectResponse:
    """Inspect multiple Spotify or YouTube links in one batch request."""
    cleaned_urls = [u.strip() for u in payload.urls if u.strip()]
    if not cleaned_urls:
        raise HTTPException(status_code=400, detail="Please provide at least one URL.")

    loop = asyncio.get_running_loop()
    items: list[InspectResponse] = []
    errors: list[dict[str, str]] = []

    for url in cleaned_urls:
        try:
            res = await loop.run_in_executor(None, inspect_url, url)
            items.append(res)
        except Exception as exc:  # noqa: BLE001
            errors.append({"url": url, "error": str(exc)})

    return BatchInspectResponse(items=items, errors=errors)


@app.post("/api/lyrics", response_model=LyricsResponse)
async def lyrics_endpoint(payload: LyricsRequest) -> LyricsResponse:
    """Fetch synchronized or plain lyrics preview for a track."""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, fetch_lyrics_preview, payload.title, payload.artist)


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


@app.post("/api/jobs/{job_id}/pause", response_model=JobStatus)
async def pause_job_endpoint(job_id: str) -> JobStatus:
    """Pause a queued or running download job."""
    job = download_manager.pause_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found.")
    return job


@app.post("/api/jobs/{job_id}/resume", response_model=JobStatus)
async def resume_job_endpoint(job_id: str) -> JobStatus:
    """Resume a paused download job."""
    job = download_manager.resume_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found.")
    return job


@app.post("/api/jobs/{job_id}/cancel", response_model=JobStatus)
async def cancel_job_endpoint(job_id: str) -> JobStatus:
    """Cancel a queued or running download job."""
    job = download_manager.cancel_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found.")
    return job


@app.post("/api/jobs/{job_id}/retry", response_model=JobStatus)
async def retry_job_endpoint(job_id: str, failed_only: bool = False) -> JobStatus:
    """Retry a previously submitted download job (or only failed tracks when failed_only=true)."""
    job = download_manager.retry_job(job_id, failed_only=failed_only)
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
            if job.status in {"completed", "cancelled", "error"}:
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


@app.get("/api/history", response_model=list[HistoryEntry])
async def get_history_endpoint() -> list[HistoryEntry]:
    """Return persisted download history."""
    return load_history()


@app.delete("/api/history/{entry_id}")
async def delete_history_endpoint(entry_id: str) -> dict[str, bool]:
    """Delete a single entry from download history."""
    removed = delete_history_entry(entry_id)
    if not removed:
        raise HTTPException(status_code=404, detail="History entry not found.")
    return {"deleted": True}


@app.delete("/api/history")
async def clear_history_endpoint() -> dict[str, bool]:
    """Clear all saved download history entries."""
    clear_history()
    return {"cleared": True}


@app.get("/api/history/{entry_id}/audio")
async def history_audio_endpoint(entry_id: str) -> FileResponse:
    """Stream a completed audio track from history for the built-in preview player."""
    entry = next((e for e in load_history() if e.id == entry_id), None)
    if not entry or not entry.file_path:
        raise HTTPException(status_code=404, detail="Audio entry not found.")
    path = Path(entry.file_path)
    if not path.exists() or path.suffix.lower() == ".zip":
        raise HTTPException(status_code=404, detail="Audio file unavailable for inline preview.")
    return FileResponse(path=str(path))


@app.get("/api/history/{entry_id}/tags", response_model=AudioTagsResponse)
async def history_tags_endpoint(entry_id: str) -> AudioTagsResponse:
    """Read embedded Mutagen metadata tags and audio specs for a history entry."""
    entry = next((e for e in load_history() if e.id == entry_id), None)
    if not entry or not entry.file_path:
        raise HTTPException(status_code=404, detail="Audio entry not found.")
    path = Path(entry.file_path)
    if not path.exists() or path.suffix.lower() == ".zip":
        raise HTTPException(status_code=404, detail="Audio file unavailable for tag inspection.")
    try:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, read_embedded_tags, path)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/folders", response_model=FolderLibraryResponse)
async def get_folders_endpoint() -> FolderLibraryResponse:
    """Scan the active music library folder and return folders, tracks, and smart rules."""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, scan_library, download_manager.base_dir)


@app.post("/api/folders", response_model=FolderOperationResponse)
async def create_folder_endpoint(payload: CreateFolderRequest) -> FolderOperationResponse:
    """Create a music folder, optionally save an auto-rule, and copy/move tracks into it."""
    try:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(
            None, create_folder_and_populate, download_manager.base_dir, payload
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"Could not create folder: {exc}") from exc


@app.post("/api/folders/transfer", response_model=FolderOperationResponse)
async def transfer_tracks_endpoint(payload: TransferTracksRequest) -> FolderOperationResponse:
    """Move or duplicate selected audio tracks into a target folder."""
    try:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(
            None,
            transfer_tracks,
            download_manager.base_dir,
            payload.source_paths,
            payload.target_folder,
            payload.action,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"Could not transfer tracks: {exc}") from exc


@app.post("/api/folders/organize", response_model=FolderOperationResponse)
async def organize_library_endpoint(payload: OrganizeLibraryRequest) -> FolderOperationResponse:
    """Bulk-organize library tracks into metadata subfolders (Artist/Album, Artist, Album, Genre)."""
    try:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(
            None, organize_library, download_manager.base_dir, payload
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"Could not organize library: {exc}") from exc


@app.post("/api/folders/rules/{rule_id}/sync", response_model=FolderOperationResponse)
async def sync_folder_rule_endpoint(rule_id: str) -> FolderOperationResponse:
    """Re-apply a saved smart folder rule against current tracks in the library."""
    try:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(
            None, sync_folder_rule, download_manager.base_dir, rule_id
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.delete("/api/folders/rules/{rule_id}")
async def delete_folder_rule_endpoint(rule_id: str) -> dict[str, bool]:
    """Delete a saved smart folder rule without deleting audio files."""
    removed = delete_folder_rule(rule_id)
    if not removed:
        raise HTTPException(status_code=404, detail="Folder rule not found.")
    return {"deleted": True}


@app.get("/api/folders/audio")
async def folder_audio_endpoint(path: str) -> FileResponse:
    """Stream an audio file safely from inside the active music library folder."""
    try:
        resolved = _safe_resolve_inside(download_manager.base_dir, path)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not resolved.exists() or not resolved.is_file():
        raise HTTPException(status_code=404, detail="Audio file not found.")
    if resolved.suffix.lower() not in AUDIO_EXTENSIONS:
        raise HTTPException(status_code=400, detail="Unsupported audio file type.")
    return FileResponse(path=str(resolved))


@app.get("/api/folders/duplicates", response_model=DuplicatesScanResponse)
async def folder_duplicates_endpoint() -> DuplicatesScanResponse:
    """Scan the active music library for duplicate artist+title tracks."""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, find_duplicate_tracks, download_manager.base_dir)


@app.post("/api/folders/delete", response_model=FolderOperationResponse)
async def folder_delete_endpoint(payload: DeleteTracksRequest) -> FolderOperationResponse:
    """Safely delete selected audio files (and matching .lrc sidecars) inside the active library."""
    try:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(
            None, delete_library_tracks, download_manager.base_dir, payload.source_paths
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"Could not delete files: {exc}") from exc


@app.get("/api/folders/tags", response_model=AudioTagsResponse)
async def folder_get_tags_endpoint(path: str) -> AudioTagsResponse:
    """Read embedded Mutagen tags and audio specs for a library file."""
    try:
        resolved = _safe_resolve_inside(download_manager.base_dir, path)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not resolved.exists() or not resolved.is_file():
        raise HTTPException(status_code=404, detail="Audio file not found.")
    if resolved.suffix.lower() not in AUDIO_EXTENSIONS:
        raise HTTPException(status_code=400, detail="Unsupported audio file type.")
    try:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, read_embedded_tags, resolved)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/folders/tags", response_model=AudioTagsResponse)
async def folder_update_tags_endpoint(payload: UpdateFileTagsRequest) -> AudioTagsResponse:
    """Edit embedded Mutagen tags in-place on a library file."""
    try:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(
            None, update_library_track_tags, download_manager.base_dir, payload
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"Could not update tags: {exc}") from exc


@app.get("/api/folders/cover")
async def folder_cover_endpoint(path: str) -> Response:
    """Serve embedded cover artwork bytes for a library audio file."""
    try:
        resolved = _safe_resolve_inside(download_manager.base_dir, path)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not resolved.exists() or not resolved.is_file():
        raise HTTPException(status_code=404, detail="Audio file not found.")
    loop = asyncio.get_running_loop()
    result = await loop.run_in_executor(None, read_embedded_cover, resolved)
    if result is None:
        raise HTTPException(status_code=404, detail="No embedded cover art found.")
    data, mime = result
    return Response(content=data, media_type=mime, headers={"Cache-Control": "no-cache"})


@app.post("/api/folders/convert", response_model=ConvertTracksResponse)
async def folder_convert_endpoint(payload: ConvertTracksRequest) -> ConvertTracksResponse:
    """Convert selected library tracks to another audio format via bundled FFmpeg."""
    try:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(
            None, convert_library_tracks, download_manager.base_dir, payload
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/folders/rename", response_model=FolderOperationResponse)
async def folder_rename_endpoint(payload: RenameFolderRequest) -> FolderOperationResponse:
    """Rename a subfolder inside the active library and update rules/history."""
    try:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(
            None,
            rename_library_folder,
            download_manager.base_dir,
            payload.folder,
            payload.new_name,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"Could not rename folder: {exc}") from exc


@app.post("/api/folders/delete-folder")
async def folder_delete_empty_endpoint(payload: DeleteFolderRequest) -> dict[str, Any]:
    """Delete an empty subfolder inside the active library."""
    try:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(
            None, delete_empty_folder, download_manager.base_dir, payload.folder
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"Could not delete folder: {exc}") from exc


@app.get("/api/folders/playlist.m3u8")
async def folder_playlist_m3u_endpoint(folder: str = "__all__") -> Response:
    """Export tracks in the active library (or a subfolder) as an #EXTM3U playlist."""
    try:
        loop = asyncio.get_running_loop()
        content = await loop.run_in_executor(
            None, export_folder_m3u, download_manager.base_dir, folder
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    raw_name = (
        "NeedleDrop-Library"
        if folder in {"__all__", ""}
        else folder.replace("\\", "/").split("/")[-1]
    )
    safe_name = sanitize_filename(raw_name, fallback="playlist") + ".m3u8"
    return Response(
        content=content,
        media_type="audio/x-mpegurl",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}"'},
    )


@app.get("/api/maintenance/status", response_model=CacheMaintenanceResponse)
async def maintenance_status_endpoint() -> CacheMaintenanceResponse:
    """Return size and file count of temporary NeedleDrop cache folders."""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, get_cache_status)


@app.post("/api/maintenance/clean-cache", response_model=CacheMaintenanceResponse)
async def maintenance_clean_cache_endpoint() -> CacheMaintenanceResponse:
    """Clean temporary download bundles and scratch files without touching user music or settings."""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, clean_temporary_cache)


@app.get("/api/stems/engine", response_model=StemEngineStatus)
async def stems_engine_status_endpoint() -> StemEngineStatus:
    """Return Stem Studio engine status (Fast DSP vs optional ~2 GB Demucs AI engine)."""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, stem_manager.get_engine_status)


@app.post("/api/stems/engine/install", response_model=StemEngineStatus)
async def stems_engine_install_endpoint() -> StemEngineStatus:
    """Start background installation of the optional ~2 GB PyTorch/Demucs AI engine."""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, stem_manager.start_engine_install)


@app.get("/api/stems/projects", response_model=list[StemProject])
async def stems_list_projects_endpoint() -> list[StemProject]:
    """List saved Stem Studio projects inside <library>/Stems/."""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, stem_manager.list_projects, download_manager.base_dir)


@app.delete("/api/stems/projects/{project_id}")
async def stems_delete_project_endpoint(project_id: str) -> dict[str, bool]:
    """Delete a saved Stem Studio project folder safely inside <library>/Stems/."""
    loop = asyncio.get_running_loop()
    removed = await loop.run_in_executor(
        None, stem_manager.delete_project, download_manager.base_dir, project_id
    )
    if not removed:
        raise HTTPException(status_code=404, detail="Stem project not found.")
    return {"deleted": True}


@app.post("/api/stems/separate", response_model=StemJobStatus)
async def stems_separate_endpoint(payload: StemSeparateRequest) -> StemJobStatus:
    """Queue stem separation for an installed library track or media URL."""
    try:
        return stem_manager.enqueue_separation(
            download_manager.base_dir, payload, download_manager
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/stems/jobs/{job_id}", response_model=StemJobStatus)
async def stems_job_status_endpoint(job_id: str) -> StemJobStatus:
    """Poll progress and result for a stem separation job."""
    job = stem_manager.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Stem separation job not found.")
    return job


@app.post("/api/stems/export", response_model=StemExportResponse)
async def stems_export_endpoint(payload: StemExportRequest) -> StemExportResponse:
    """Bounce a custom weighted stem mix to WAV, FLAC, or MP3."""
    try:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(
            None, stem_manager.export_mix, download_manager.base_dir, payload
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/stems/audio")
async def stems_audio_endpoint(path: str) -> FileResponse:
    """Stream a separated stem or exported mix safely from inside the active library."""
    try:
        resolved = _safe_resolve_inside(download_manager.base_dir, path)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not resolved.exists() or not resolved.is_file():
        raise HTTPException(status_code=404, detail="Stem audio file not found.")
    if resolved.suffix.lower() not in AUDIO_EXTENSIONS:
        raise HTTPException(status_code=400, detail="Unsupported audio file type.")
    return FileResponse(path=str(resolved), headers={"Cache-Control": "no-cache"})


@app.get("/api/settings", response_model=UserSettings)
async def get_settings() -> UserSettings:
    """Return current user preferences."""
    if not _current_settings.download_dir:
        _current_settings.download_dir = str(download_manager.base_dir)
    return _current_settings


@app.post("/api/settings", response_model=UserSettings)
async def update_settings(payload: UserSettings) -> UserSettings:
    """Update and persist user preferences."""
    global _current_settings
    if payload.download_dir.strip():
        try:
            download_manager.set_base_dir(payload.download_dir)
        except OSError as exc:
            raise HTTPException(status_code=400, detail=f"Invalid download folder: {exc}") from exc
    _current_settings = payload
    try:
        _save_settings(payload)
    except OSError:
        pass
    return _current_settings


@app.get("/favicon.ico", include_in_schema=False)
async def favicon() -> FileResponse:
    ico = ICONS_DIR / "needledrop.ico"
    if ico.exists():
        return FileResponse(str(ico), media_type="image/x-icon")
    raise HTTPException(status_code=404, detail="Favicon not found.")


@app.get("/icon.png", include_in_schema=False)
async def app_icon() -> FileResponse:
    png = ICONS_DIR / "needledrop.png"
    if png.exists():
        return FileResponse(str(png), media_type="image/png")
    raise HTTPException(status_code=404, detail="Icon not found.")


# Static web assets
if (WEB_DIR / "assets").exists():
    app.mount("/assets", StaticFiles(directory=str(WEB_DIR / "assets")), name="assets")
if WEB_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")


@app.get("/", include_in_schema=False)
async def serve_index() -> FileResponse:
    """Serve the single-page NeedleDrop web/desktop interface."""
    index_path = WEB_DIR / "index.html"
    if not index_path.exists():
        raise HTTPException(status_code=404, detail="Web UI assets not found.")
    return FileResponse(str(index_path))
