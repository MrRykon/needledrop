"""URL classification, bundled FFmpeg resolution, metadata tagging, history, and download manager."""

from __future__ import annotations

import asyncio
import json
import logging
import mimetypes
import re
import shutil
import tempfile
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlparse

import requests
from mutagen.flac import FLAC, Picture
from mutagen.id3 import (
    APIC,
    ID3,
    TALB,
    TCON,
    TDRC,
    TIT2,
    TPE1,
    TRCK,
    TSRC,
    USLT,
    Encoding,
    ID3NoHeaderError,
)
from mutagen.mp3 import MP3
from mutagen.mp4 import MP4, MP4Cover
from mutagen.oggopus import OggOpus
from mutagen.wave import WAVE

from needledrop.models import (
    AudioFormat,
    DownloadRequest,
    HistoryEntry,
    InspectResponse,
    JobStatus,
    LyricsResponse,
    SourceType,
    TrackMetadata,
)

logger = logging.getLogger(__name__)

_SAFE_NAME_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_SPOTIFY_URI_RE = re.compile(r"^spotify:(track|album|playlist|artist):([A-Za-z0-9]+)$")
_SPOTIFY_PATH_RE = re.compile(r"^/(?:intl-[a-z]{2}/)?(track|album|playlist|artist)/([A-Za-z0-9]+)")
_LRC_TIMESTAMP_RE = re.compile(r"\[\d{1,2}:\d{2}(?:\.\d{1,3})?\]")

HISTORY_FILE = Path.home() / ".needledrop" / "history.json"


def default_library_dir() -> Path:
    """Return the default user music folder for NeedleDrop downloads."""
    music_dir = Path.home() / "Music" / "NeedleDrop"
    try:
        music_dir.mkdir(parents=True, exist_ok=True)
        return music_dir
    except OSError:
        fallback = Path.home() / ".needledrop" / "downloads"
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback


def resolve_ffmpeg_path() -> tuple[Optional[str], str]:
    """Locate FFmpeg executable, preferring system PATH then bundled imageio-ffmpeg.

    Returns a tuple of (executable_path, source) where source is
    'system', 'bundled', or 'missing'.
    """
    system_ffmpeg = shutil.which("ffmpeg")
    if system_ffmpeg:
        return system_ffmpeg, "system"

    try:
        import imageio_ffmpeg

        bundled = imageio_ffmpeg.get_ffmpeg_exe()
        if bundled and Path(bundled).exists():
            return str(bundled), "bundled"
    except Exception as exc:  # noqa: BLE001
        logger.debug("Bundled imageio-ffmpeg unavailable: %s", exc)

    return None, "missing"


def detect_source(query: str) -> SourceType:
    """Classify a Spotify URL/URI, YouTube/YouTube Music URL, or plain search query."""
    cleaned = query.strip()
    if not cleaned:
        return SourceType.search

    uri_match = _SPOTIFY_URI_RE.match(cleaned)
    if uri_match:
        return SourceType(f"spotify_{uri_match.group(1)}")

    # Allow URLs without scheme (e.g. open.spotify.com/track/...)
    candidate = cleaned if "://" in cleaned else f"https://{cleaned}"
    parsed = urlparse(candidate)
    host = (parsed.hostname or "").lower()
    path = parsed.path or ""

    if host in {"open.spotify.com", "play.spotify.com"}:
        path_match = _SPOTIFY_PATH_RE.match(path)
        if path_match:
            return SourceType(f"spotify_{path_match.group(1)}")

    if host in {
        "youtube.com",
        "www.youtube.com",
        "m.youtube.com",
        "music.youtube.com",
        "youtu.be",
        "www.youtu.be",
    }:
        if path.startswith("/playlist") or (
            "list=" in parsed.query and not path.startswith("/watch") and host != "youtu.be"
        ):
            return SourceType.youtube_playlist
        if (
            host in {"youtu.be", "www.youtu.be"}
            and path.strip("/")
            or path.startswith("/watch")
            or path.startswith("/shorts/")
        ):
            return SourceType.youtube_video

    return SourceType.search


def sanitize_filename(name: str, fallback: str = "track") -> str:
    """Strip path separators and reserved filesystem characters from a filename."""
    cleaned = _SAFE_NAME_RE.sub("_", name).strip(" .")
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned[:180] or fallback


def render_output_stem(template: str, meta: TrackMetadata) -> str:
    """Render an output filename template safely using normalized track metadata."""
    artists_str = ", ".join(meta.artists) if meta.artists else "Unknown Artist"
    safe_map = {
        "artists": artists_str,
        "artist": meta.artists[0] if meta.artists else "Unknown Artist",
        "title": meta.title,
        "album": meta.album or "Single",
        "year": str(meta.year) if meta.year else "",
        "track_number": f"{meta.track_number:02d}" if meta.track_number else "",
    }
    try:
        rendered = template.format(**safe_map)
    except (KeyError, ValueError, IndexError):
        rendered = f"{artists_str} - {meta.title}"
    return sanitize_filename(rendered, fallback=sanitize_filename(meta.title))


def _song_to_track_metadata(song: Any, source: SourceType = SourceType.spotify_track) -> TrackMetadata:
    """Convert a spotdl Song object into a normalized TrackMetadata record."""
    artists = list(getattr(song, "artists", None) or [])
    if not artists and getattr(song, "artist", None):
        artists = [song.artist]
    genres = list(getattr(song, "genres", None) or [])
    raw_year = getattr(song, "year", None)
    year = int(raw_year) if isinstance(raw_year, int) and 1900 <= raw_year <= 2100 else None
    raw_track_num = getattr(song, "track_number", None)
    track_number = int(raw_track_num) if isinstance(raw_track_num, int) and raw_track_num >= 1 else None
    raw_dur = getattr(song, "duration", None)
    duration_sec = int(raw_dur) if isinstance(raw_dur, (int, float)) and raw_dur >= 0 else None

    return TrackMetadata(
        id=str(getattr(song, "song_id", None) or uuid.uuid4().hex[:12]),
        title=str(getattr(song, "name", "Untitled")),
        artists=artists,
        album=str(getattr(song, "album_name", "") or ""),
        year=year,
        track_number=track_number,
        genre=genres[0] if genres else "",
        duration_sec=duration_sec,
        cover_url=getattr(song, "cover_url", None),
        source=source,
        source_url=str(getattr(song, "url", "") or ""),
        isrc=getattr(song, "isrc", None),
        lyrics_available=bool(getattr(song, "lyrics", None)),
    )


def _normalize_spotify_url(url: str, source: SourceType) -> str:
    """Normalize spotify: URIs and locale-prefixed Spotify URLs."""
    cleaned = url.strip()
    uri_match = _SPOTIFY_URI_RE.match(cleaned)
    if uri_match:
        return f"https://open.spotify.com/{uri_match.group(1)}/{uri_match.group(2)}"
    if "://" not in cleaned:
        cleaned = f"https://{cleaned}"
    return re.sub(r"/intl-[a-z]{2}/", "/", cleaned)


def inspect_url(url: str) -> InspectResponse:
    """Inspect a Spotify or YouTube link and return normalized track metadata."""
    cleaned = url.strip()
    if not cleaned:
        raise ValueError("Please enter a Spotify or YouTube URL.")

    source = detect_source(cleaned)

    if source in {
        SourceType.spotify_track,
        SourceType.spotify_album,
        SourceType.spotify_playlist,
        SourceType.spotify_artist,
    }:
        from spotdl.types.album import Album
        from spotdl.types.artist import Artist
        from spotdl.types.playlist import Playlist
        from spotdl.types.song import Song

        normalized_url = _normalize_spotify_url(cleaned, source)
        if source == SourceType.spotify_track:
            song = Song.from_url(normalized_url)
            return InspectResponse(
                source=source,
                collection_title=song.album_name or song.name,
                tracks=[_song_to_track_metadata(song, source)],
            )
        if source == SourceType.spotify_album:
            album = Album.from_url(normalized_url)
            songs = [Song.from_url(u) for u in album.urls]
            return InspectResponse(
                source=source,
                collection_title=album.name,
                tracks=[_song_to_track_metadata(s, source) for s in songs],
            )
        if source == SourceType.spotify_playlist:
            playlist = Playlist.from_url(normalized_url)
            songs = [Song.from_url(u) for u in playlist.urls]
            return InspectResponse(
                source=source,
                collection_title=playlist.name,
                tracks=[_song_to_track_metadata(s, source) for s in songs],
            )
        artist = Artist.from_url(normalized_url)
        songs = [Song.from_url(u) for u in artist.urls]
        return InspectResponse(
            source=source,
            collection_title=artist.name,
            tracks=[_song_to_track_metadata(s, source) for s in songs],
        )

    # YouTube / YouTube Music / Search via yt-dlp
    import yt_dlp

    ydl_opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": "in_playlist",
        "skip_download": True,
    }
    query_target = cleaned if source != SourceType.search else f"ytsearch5:{cleaned}"

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(query_target, download=False)

    if not info:
        raise RuntimeError("No metadata was returned for that link.")

    entries = info.get("entries")
    if entries is not None:
        tracks: list[TrackMetadata] = []
        for idx, entry in enumerate(entries, start=1):
            if not entry:
                continue
            entry_url = entry.get("url") or entry.get("webpage_url") or ""
            if entry_url and not entry_url.startswith("http"):
                entry_url = f"https://www.youtube.com/watch?v={entry_url}"
            artist_name = (
                entry.get("artist")
                or entry.get("uploader")
                or entry.get("channel")
                or "Unknown Artist"
            )
            thumb = entry.get("thumbnail")
            if not thumb and entry.get("thumbnails"):
                thumb = entry["thumbnails"][-1].get("url")
            tracks.append(
                TrackMetadata(
                    id=str(entry.get("id") or f"yt-{idx}"),
                    title=str(entry.get("title") or "Untitled"),
                    artists=[str(artist_name)],
                    album=str(entry.get("album") or info.get("title") or ""),
                    year=_extract_year(entry.get("upload_date") or entry.get("release_year")),
                    track_number=idx,
                    genre=str(entry.get("genre") or ""),
                    duration_sec=int(entry["duration"]) if entry.get("duration") else None,
                    cover_url=thumb,
                    source=source,
                    source_url=entry_url,
                    lyrics_available=False,
                )
            )
        return InspectResponse(
            source=source,
            collection_title=info.get("title") or "Search Results",
            tracks=tracks,
        )

    artist_name = (
        info.get("artist")
        or info.get("uploader")
        or info.get("channel")
        or "Unknown Artist"
    )
    thumb = info.get("thumbnail")
    if not thumb and info.get("thumbnails"):
        thumb = info["thumbnails"][-1].get("url")

    track = TrackMetadata(
        id=str(info.get("id") or uuid.uuid4().hex[:12]),
        title=str(info.get("title") or "Untitled"),
        artists=[str(artist_name)],
        album=str(info.get("album") or ""),
        year=_extract_year(info.get("release_year") or info.get("upload_date")),
        track_number=1,
        genre=str(info.get("genre") or ""),
        duration_sec=int(info["duration"]) if info.get("duration") else None,
        cover_url=thumb,
        source=source,
        source_url=str(info.get("webpage_url") or cleaned),
        lyrics_available=False,
    )
    return InspectResponse(source=source, collection_title=track.title, tracks=[track])


def _extract_year(raw: Any) -> Optional[int]:
    if raw is None:
        return None
    text = str(raw).strip()
    match = re.match(r"^(\d{4})", text)
    if match:
        yr = int(match.group(1))
        if 1900 <= yr <= 2100:
            return yr
    return None


def _guess_image_mime(data: bytes, url: Optional[str] = None) -> str:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "image/webp"
    if url:
        guessed, _ = mimetypes.guess_type(url)
        if guessed and guessed.startswith("image/"):
            return guessed
    return "image/jpeg"


def _apply_id3_frames(
    tags: ID3,
    meta: TrackMetadata,
    cover_bytes: Optional[bytes] = None,
    lyrics: Optional[str] = None,
) -> None:
    """Write ID3v2.4 frames shared by MP3 and WAVE containers."""
    artists_str = ", ".join(meta.artists) if meta.artists else ""
    tags.delall("TIT2")
    tags.add(TIT2(encoding=Encoding.UTF8, text=meta.title))
    if artists_str:
        tags.delall("TPE1")
        tags.add(TPE1(encoding=Encoding.UTF8, text=artists_str))
    if meta.album:
        tags.delall("TALB")
        tags.add(TALB(encoding=Encoding.UTF8, text=meta.album))
    if meta.year:
        tags.delall("TDRC")
        tags.add(TDRC(encoding=Encoding.UTF8, text=str(meta.year)))
    if meta.track_number:
        tags.delall("TRCK")
        tags.add(TRCK(encoding=Encoding.UTF8, text=str(meta.track_number)))
    if meta.genre:
        tags.delall("TCON")
        tags.add(TCON(encoding=Encoding.UTF8, text=meta.genre))
    if meta.isrc:
        tags.delall("TSRC")
        tags.add(TSRC(encoding=Encoding.UTF8, text=meta.isrc))
    if lyrics:
        tags.delall("USLT")
        tags.add(USLT(encoding=Encoding.UTF8, lang="eng", desc="", text=lyrics))
    if cover_bytes:
        tags.delall("APIC")
        mime = _guess_image_mime(cover_bytes, meta.cover_url)
        tags.add(
            APIC(
                encoding=Encoding.UTF8,
                mime=mime,
                type=3,
                desc="Cover",
                data=cover_bytes,
            )
        )


def embed_metadata(
    file_path: Path,
    meta: TrackMetadata,
    cover_bytes: Optional[bytes] = None,
    lyrics: Optional[str] = None,
) -> None:
    """Embed full metadata, album art, ISRC, and lyrics into an audio file via Mutagen."""
    ext = file_path.suffix.lower()
    artists_str = ", ".join(meta.artists) if meta.artists else ""

    if ext == ".flac":
        audio = FLAC(str(file_path))
        audio["title"] = meta.title
        if artists_str:
            audio["artist"] = artists_str
        if meta.album:
            audio["album"] = meta.album
        if meta.year:
            audio["date"] = str(meta.year)
        if meta.track_number:
            audio["tracknumber"] = str(meta.track_number)
        if meta.genre:
            audio["genre"] = meta.genre
        if meta.isrc:
            audio["isrc"] = meta.isrc
        if lyrics:
            audio["lyrics"] = lyrics
        if cover_bytes:
            pic = Picture()
            pic.type = 3
            pic.mime = _guess_image_mime(cover_bytes, meta.cover_url)
            pic.desc = "Cover"
            pic.data = cover_bytes
            audio.clear_pictures()
            audio.add_picture(pic)
        audio.save()
        return

    if ext == ".mp3":
        try:
            mp3 = MP3(str(file_path), ID3=ID3)
        except ID3NoHeaderError:
            mp3 = MP3(str(file_path))
        if mp3.tags is None:
            mp3.add_tags()
        assert isinstance(mp3.tags, ID3)
        _apply_id3_frames(mp3.tags, meta, cover_bytes, lyrics)
        mp3.save(v2_version=4)
        return

    if ext in {".m4a", ".mp4"}:
        mp4 = MP4(str(file_path))
        if mp4.tags is None:
            mp4.add_tags()
        mp4["\xa9nam"] = [meta.title]
        if artists_str:
            mp4["\xa9ART"] = [artists_str]
        if meta.album:
            mp4["\xa9alb"] = [meta.album]
        if meta.year:
            mp4["\xa9day"] = [str(meta.year)]
        if meta.track_number:
            mp4["trkn"] = [(meta.track_number, 0)]
        if meta.genre:
            mp4["\xa9gen"] = [meta.genre]
        if meta.isrc:
            mp4["----:com.apple.iTunes:ISRC"] = [meta.isrc.encode("utf-8")]
        if lyrics:
            mp4["\xa9lyr"] = [lyrics]
        if cover_bytes:
            mime = _guess_image_mime(cover_bytes, meta.cover_url)
            img_fmt = MP4Cover.FORMAT_PNG if mime == "image/png" else MP4Cover.FORMAT_JPEG
            mp4["covr"] = [MP4Cover(cover_bytes, imageformat=img_fmt)]
        mp4.save()
        return

    if ext == ".opus":
        opus = OggOpus(str(file_path))
        opus["title"] = meta.title
        if artists_str:
            opus["artist"] = artists_str
        if meta.album:
            opus["album"] = meta.album
        if meta.year:
            opus["date"] = str(meta.year)
        if meta.track_number:
            opus["tracknumber"] = str(meta.track_number)
        if meta.genre:
            opus["genre"] = meta.genre
        if meta.isrc:
            opus["isrc"] = meta.isrc
        if lyrics:
            opus["lyrics"] = lyrics
        if cover_bytes:
            import base64

            pic = Picture()
            pic.type = 3
            pic.mime = _guess_image_mime(cover_bytes, meta.cover_url)
            pic.desc = "Cover"
            pic.data = cover_bytes
            encoded = base64.b64encode(pic.write()).decode("ascii")
            opus["metadata_block_picture"] = [encoded]
        opus.save()
        return

    if ext == ".wav":
        wav = WAVE(str(file_path))
        if wav.tags is None:
            wav.add_tags()
        assert isinstance(wav.tags, ID3)
        _apply_id3_frames(wav.tags, meta, cover_bytes, lyrics)
        wav.save()
        return

    raise ValueError(f"Unsupported audio format for metadata embedding: {ext}")


def _fetch_cover_bytes(cover_url: Optional[str]) -> Optional[bytes]:
    if not cover_url or not cover_url.startswith(("http://", "https://")):
        return None
    try:
        resp = requests.get(cover_url, timeout=15)
        resp.raise_for_status()
        return resp.content
    except requests.RequestException as exc:
        logger.warning("Could not fetch cover art from %s: %s", cover_url, exc)
        return None


def _fetch_lyrics(meta: TrackMetadata) -> Optional[str]:
    return fetch_lyrics_preview(
        title=meta.title,
        artist=meta.artists[0] if meta.artists else "",
    ).lyrics


def fetch_lyrics_preview(title: str, artist: str = "") -> LyricsResponse:
    """Look up synchronized or plain lyrics using syncedlyrics."""
    query = f"{artist} {title}".strip()
    if not query:
        return LyricsResponse(lyrics=None, synced=False)
    try:
        import syncedlyrics

        result = syncedlyrics.search(query)
        if not result:
            return LyricsResponse(lyrics=None, synced=False)
        return LyricsResponse(
            lyrics=result,
            synced=bool(_LRC_TIMESTAMP_RE.search(result)),
        )
    except Exception as exc:  # noqa: BLE001
        logger.debug("Lyrics lookup skipped for %s: %s", query, exc)
        return LyricsResponse(lyrics=None, synced=False)


# ---------------------------------------------------------------------------
# Persistent Download History Store
# ---------------------------------------------------------------------------

def load_history() -> list[HistoryEntry]:
    """Load download history entries from ~/.needledrop/history.json."""
    if not HISTORY_FILE.exists():
        return []
    try:
        raw = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
        if isinstance(raw, list):
            return [HistoryEntry.model_validate(item) for item in raw]
    except (OSError, ValueError):
        pass
    return []


def _save_history(entries: list[HistoryEntry]) -> None:
    try:
        HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
        HISTORY_FILE.write_text(
            json.dumps([e.model_dump(mode="json") for e in entries[:250]], indent=2),
            encoding="utf-8",
        )
    except OSError as exc:
        logger.warning("Could not save history: %s", exc)


def append_history(entry: HistoryEntry) -> None:
    """Prepend a new completed download to history."""
    entries = load_history()
    entries.insert(0, entry)
    _save_history(entries)


def delete_history_entry(entry_id: str) -> bool:
    """Remove a single history entry by ID."""
    entries = load_history()
    kept = [e for e in entries if e.id != entry_id]
    if len(kept) == len(entries):
        return False
    _save_history(kept)
    return True


def clear_history() -> None:
    """Clear all saved download history entries."""
    _save_history([])


class DownloadManager:
    """Manages asynchronous background audio download and tagging jobs."""

    def __init__(self, base_dir: Optional[Path] = None) -> None:
        self.base_dir = base_dir or default_library_dir()
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self._jobs: dict[str, JobStatus] = {}
        self._files: dict[str, Path] = {}
        self._executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="needledrop")

    def set_base_dir(self, path: str) -> Path:
        """Update the target download folder if non-empty."""
        target = Path(path).expanduser() if path.strip() else default_library_dir()
        target.mkdir(parents=True, exist_ok=True)
        self.base_dir = target
        return target

    def get_job(self, job_id: str) -> Optional[JobStatus]:
        return self._jobs.get(job_id)

    def get_file(self, job_id: str) -> Optional[Path]:
        path = self._files.get(job_id)
        if path and path.exists():
            return path
        return None

    def enqueue(self, req: DownloadRequest) -> JobStatus:
        job_id = uuid.uuid4().hex[:12]
        status = JobStatus(
            job_id=job_id,
            status="queued",
            progress=0,
            current_track=req.tracks[0].title,
            completed_tracks=0,
            total_tracks=len(req.tracks),
        )
        self._jobs[job_id] = status

        loop = asyncio.get_running_loop()
        loop.create_task(self._run_job(job_id, req))
        return status

    def _update(self, job_id: str, **kwargs: Any) -> None:
        job = self._jobs[job_id]
        updated = job.model_copy(update=kwargs)
        self._jobs[job_id] = updated

    async def _run_job(self, job_id: str, req: DownloadRequest) -> None:
        loop = asyncio.get_running_loop()
        try:
            output_path = await loop.run_in_executor(
                self._executor, self._execute_sync, job_id, req
            )
            self._files[job_id] = output_path
            size_bytes = output_path.stat().st_size
            self._update(
                job_id,
                status="completed",
                progress=100,
                completed_tracks=len(req.tracks),
                output_filename=output_path.name,
                file_path=str(output_path),
                file_size_bytes=size_bytes,
                error=None,
            )

            # Record completed download in persistent history
            primary = req.tracks[0]
            append_history(
                HistoryEntry(
                    id=job_id,
                    title=(
                        f"{len(req.tracks)} tracks ({primary.album or primary.title})"
                        if len(req.tracks) > 1
                        else primary.title
                    ),
                    artists=primary.artists,
                    album=primary.album,
                    format=req.format,
                    file_path=str(output_path),
                    output_filename=output_path.name,
                    file_size_bytes=size_bytes,
                    cover_url=primary.cover_url,
                    source=primary.source,
                    source_url=primary.source_url,
                    downloaded_at=datetime.now(timezone.utc).isoformat(),
                )
            )
        except Exception as exc:  # noqa: BLE001
            logger.exception("Download job %s failed", job_id)
            self._update(
                job_id,
                status="error",
                error=str(exc) or "Download failed. Please check the URL and try again.",
            )

    def _execute_sync(self, job_id: str, req: DownloadRequest) -> Path:
        ffmpeg_path, _ = resolve_ffmpeg_path()
        if not ffmpeg_path:
            raise RuntimeError(
                "FFmpeg was not found (neither system nor bundled). Reinstall NeedleDrop or install FFmpeg."
            )

        self.base_dir.mkdir(parents=True, exist_ok=True)
        total = len(req.tracks)
        is_single = total == 1
        job_dir = (
            self.base_dir
            if is_single
            else Path(tempfile.mkdtemp(prefix=f"nd_{job_id}_", dir=str(self.base_dir)))
        )
        produced_files: list[Path] = []

        for idx, meta in enumerate(req.tracks):
            base_pct = int((idx / total) * 100)
            slice_pct = 100 / total
            stem = render_output_stem(req.output_template, meta)

            self._update(
                job_id,
                status="fetching",
                progress=min(95, int(base_pct + slice_pct * 0.15)),
                current_track=meta.title,
                completed_tracks=idx,
            )

            audio_file = self._download_single_track(
                meta=meta,
                dest_dir=job_dir,
                stem=stem,
                fmt=req.format,
                bitrate=req.bitrate,
                ffmpeg_path=ffmpeg_path,
                on_converting=lambda bp=base_pct, sp=slice_pct: self._update(
                    job_id,
                    status="converting",
                    progress=min(95, int(bp + sp * 0.65)),
                ),
            )

            self._update(
                job_id,
                status="tagging",
                progress=min(98, int(base_pct + slice_pct * 0.85)),
                current_track=meta.title,
            )
            cover_bytes = _fetch_cover_bytes(meta.cover_url) if req.embed_cover else None
            lyrics = _fetch_lyrics(meta) if (req.embed_lyrics or req.save_lrc_file) else None
            embed_metadata(
                audio_file,
                meta,
                cover_bytes=cover_bytes if req.embed_cover else None,
                lyrics=lyrics if req.embed_lyrics else None,
            )
            if req.save_lrc_file and lyrics:
                lrc_path = audio_file.with_suffix(".lrc")
                lrc_path.write_text(lyrics, encoding="utf-8")

            produced_files.append(audio_file)

        if len(produced_files) == 1:
            return produced_files[0]

        zip_path = self.base_dir / f"NeedleDrop_{len(produced_files)}_tracks_{job_id[:6]}.zip"
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_STORED) as zf:
            for item in produced_files:
                zf.write(item, arcname=item.name)
                if req.save_lrc_file and item.with_suffix(".lrc").exists():
                    zf.write(item.with_suffix(".lrc"), arcname=item.with_suffix(".lrc").name)
        return zip_path

    def _download_single_track(
        self,
        meta: TrackMetadata,
        dest_dir: Path,
        stem: str,
        fmt: AudioFormat,
        bitrate: str,
        ffmpeg_path: str,
        on_converting: Any,
    ) -> Path:
        if meta.source.value.startswith("spotify") and meta.source_url:
            from spotdl.download.downloader import Downloader
            from spotdl.types.song import Song

            song = Song.from_url(meta.source_url)
            downloader_opts: dict[str, Any] = {
                "format": fmt.value,
                "output": str(dest_dir / f"{stem}.{{output-ext}}"),
                "simple_tui": True,
                "ffmpeg": ffmpeg_path,
            }
            if bitrate and bitrate != "auto":
                downloader_opts["bitrate"] = bitrate
            downloader = Downloader(downloader_opts)  # type: ignore[arg-type]
            on_converting()
            _, path = downloader.download_song(song)
            if path is None or not Path(path).exists():
                raise RuntimeError(f"spotDL could not download '{meta.title}'.")
            return Path(path)

        import yt_dlp

        target_url = meta.source_url or f"ytsearch1:{' '.join(meta.artists)} {meta.title}"
        out_tmpl = str(dest_dir / f"{stem}.%(ext)s")
        postprocessor: dict[str, Any] = {
            "key": "FFmpegExtractAudio",
            "preferredcodec": fmt.value,
        }
        if fmt in {AudioFormat.mp3, AudioFormat.m4a, AudioFormat.opus}:
            postprocessor["preferredquality"] = (
                "0" if bitrate == "auto" else bitrate.replace("k", "")
            )

        ydl_opts: dict[str, Any] = {
            "format": "bestaudio/best",
            "outtmpl": out_tmpl,
            "ffmpeg_location": ffmpeg_path,
            "quiet": True,
            "no_warnings": True,
            "postprocessors": [postprocessor],
        }
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([target_url])
        on_converting()

        expected = dest_dir / f"{stem}.{fmt.value}"
        if expected.exists():
            return expected
        matches = list(dest_dir.glob(f"{stem}.*"))
        if matches:
            return matches[0]
        raise RuntimeError(f"yt-dlp did not produce an audio file for '{meta.title}'.")
