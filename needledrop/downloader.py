"""URL classification, bundled FFmpeg resolution, metadata tagging, history, and download manager."""

from __future__ import annotations

import asyncio
import io
import ipaddress
import json
import logging
import mimetypes
import os
import platform
import re
import shutil
import stat
import subprocess
import tempfile
import threading
import time
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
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
    TPE2,
    TPOS,
    TPUB,
    TRCK,
    TSRC,
    TXXX,
    UFID,
    USLT,
    Encoding,
    ID3NoHeaderError,
)
from mutagen.mp3 import MP3
from mutagen.mp4 import MP4, MP4Cover
from mutagen.oggopus import OggOpus
from mutagen.wave import WAVE

from needledrop.config.paths import get_app_paths, migrate_legacy_file
from needledrop.models import (
    AudioFormat,
    AudioTagsResponse,
    CacheMaintenanceResponse,
    DownloadRequest,
    FolderStructure,
    HistoryEntry,
    InspectResponse,
    JobStage,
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
_SPOTIFY_CLIENT_LOCK = threading.Lock()
_DENO_LOCK = threading.Lock()
_DENO_DOWNLOAD_ATTEMPTED = False
_COVER_CACHE: dict[str, bytes] = {}
_COVER_CACHE_LOCK = threading.Lock()
_COVER_CACHE_MAX_ENTRIES = 64

_LEGACY_HISTORY_FILE = Path.home() / ".needledrop" / "history.json"
HISTORY_FILE = get_app_paths().history_file
migrate_legacy_file(_LEGACY_HISTORY_FILE, HISTORY_FILE)


def ensure_spotify_client() -> Any:
    """Initialize spotDL's SpotifyClient singleton once (thread-safe, idempotent).

    Uses official Spotify Web API credentials if configured in SecretsStore/env;
    otherwise initializes the default public SpotipyFree client (no login required).
    """
    from spotdl.utils.config import DEFAULT_CONFIG
    from spotdl.utils.spotify import SpotifyClient

    with _SPOTIFY_CLIENT_LOCK:
        if SpotifyClient._instance is not None:  # pylint: disable=protected-access
            return SpotifyClient()

        from needledrop.config.store import SecretsStore

        secrets = SecretsStore()
        client_id = secrets.get("spotify", "client_id")
        client_secret = secrets.get("spotify", "client_secret")

        if client_id and client_secret:
            return SpotifyClient.init(
                client_id=client_id,
                client_secret=client_secret,
                no_cache=True,
                headless=True,
                use_official_api=True,
            )

        return SpotifyClient.init(
            client_id=DEFAULT_CONFIG["client_id"],
            client_secret=DEFAULT_CONFIG["client_secret"],
            no_cache=True,
            headless=True,
            use_official_api=False,
        )


def ensure_deno_runtime(auto_download: bool = True) -> dict[str, Any]:
    """Return yt-dlp js_runtimes options, provisioning Deno once if needed.

    Falls back to system bun/node if Deno cannot be downloaded or executed.
    """
    global _DENO_DOWNLOAD_ATTEMPTED  # noqa: PLW0603

    from spotdl.utils.config import get_spotdl_path
    from spotdl.utils.deno import (
        DENO_RELEASE_LATEST_URL,
        DENO_RELEASE_URL,
        DENO_TARGETS,
        get_deno_path,
    )

    def _deno_opts(path: Path) -> dict[str, Any]:
        return {"js_runtimes": {"deno": {"path": str(path.resolve())}}}

    existing = get_deno_path()
    if existing is not None and existing.is_file() and (
        os.name == "nt" or os.access(existing, os.X_OK)
    ):
        return _deno_opts(existing)

    if auto_download:
        with _DENO_LOCK:
            existing = get_deno_path()
            if existing is not None and existing.is_file() and (
                os.name == "nt" or os.access(existing, os.X_OK)
            ):
                return _deno_opts(existing)

            if not _DENO_DOWNLOAD_ATTEMPTED:
                _DENO_DOWNLOAD_ATTEMPTED = True
                try:
                    os_name = platform.system().lower()
                    os_arch = platform.machine().lower()
                    target = DENO_TARGETS.get(os_name, {}).get(os_arch)
                    if target:
                        latest_resp = requests.get(
                            DENO_RELEASE_LATEST_URL, allow_redirects=True, timeout=15
                        )
                        latest_resp.raise_for_status()
                        version = latest_resp.content.decode("utf-8").strip()
                        archive_url = DENO_RELEASE_URL.format(version=version, target=target)
                        archive_resp = requests.get(
                            archive_url, allow_redirects=True, timeout=60
                        )
                        archive_resp.raise_for_status()

                        deno_filename = "deno.exe" if os_name == "windows" else "deno"
                        dest_dir = Path(get_spotdl_path())
                        dest_dir.mkdir(parents=True, exist_ok=True)
                        deno_path = dest_dir / deno_filename
                        tmp_path = dest_dir / f"{deno_filename}.tmp"

                        with zipfile.ZipFile(io.BytesIO(archive_resp.content)) as zf:
                            member = next(
                                (n for n in zf.namelist() if Path(n).name == deno_filename),
                                None,
                            )
                            if member is None:
                                raise RuntimeError("Deno binary missing from release archive")
                            with zf.open(member) as src:
                                tmp_path.write_bytes(src.read())

                        if os_name in {"linux", "darwin"}:
                            tmp_path.chmod(tmp_path.stat().st_mode | stat.S_IEXEC)
                        tmp_path.replace(deno_path)
                        logger.info("Provisioned Deno %s at %s", version, deno_path)
                        return _deno_opts(deno_path)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Could not auto-provision Deno runtime: %s", exc)

    for fallback in ("bun", "node"):
        found = shutil.which(fallback)
        if found:
            return {"js_runtimes": {fallback: {"path": found}}}

    return {}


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


def resolve_track_dir(
    base_dir: Path,
    folder_structure: FolderStructure,
    meta: TrackMetadata,
    collection_folder: Optional[str] = None,
) -> Path:
    """Resolve and create the target directory for a track based on folder organization."""
    primary_artist = sanitize_filename(
        meta.album_artist or (meta.artists[0] if meta.artists else "Unknown Artist"),
        fallback="Unknown Artist",
    )
    album_name = sanitize_filename(meta.album or "Singles", fallback="Singles")

    cleaned_collection = (collection_folder or "").strip()
    if cleaned_collection:
        safe_collection = sanitize_filename(cleaned_collection, fallback=album_name)
        is_playlist = meta.source in {
            SourceType.spotify_playlist,
            SourceType.youtube_playlist,
            SourceType.apple_music_playlist,
            SourceType.amazon_music_playlist,
        }
        if is_playlist or folder_structure in {FolderStructure.flat, FolderStructure.album}:
            target = base_dir / safe_collection
        else:
            target = base_dir / primary_artist / safe_collection
    elif folder_structure == FolderStructure.artist:
        target = base_dir / primary_artist
    elif folder_structure == FolderStructure.album:
        target = base_dir / album_name
    elif folder_structure == FolderStructure.artist_album:
        target = base_dir / primary_artist / album_name
    else:
        target = base_dir

    target.mkdir(parents=True, exist_ok=True)
    return target


def _song_to_track_metadata(song: Any, source: SourceType = SourceType.spotify_track) -> TrackMetadata:
    """Convert a spotdl Song object into a normalized TrackMetadata record."""
    artists = [str(a).strip() for a in (getattr(song, "artists", None) or []) if str(a).strip()]
    if not artists and getattr(song, "artist", None):
        artists = [str(song.artist).strip()]
    genres = [str(g).strip() for g in (getattr(song, "genres", None) or []) if str(g).strip()]
    year = _extract_year(getattr(song, "year", None) or getattr(song, "date", None))
    raw_track_num = getattr(song, "track_number", None)
    track_number = (
        int(raw_track_num)
        if isinstance(raw_track_num, int) and raw_track_num >= 1
        else None
    )
    raw_total_tracks = getattr(song, "tracks_count", None)
    total_tracks = (
        int(raw_total_tracks)
        if isinstance(raw_total_tracks, int) and raw_total_tracks >= 1
        else None
    )
    raw_disc_num = getattr(song, "disc_number", None)
    disc_number = (
        int(raw_disc_num)
        if isinstance(raw_disc_num, int) and raw_disc_num >= 1
        else None
    )
    raw_total_discs = getattr(song, "disc_count", None)
    total_discs = (
        int(raw_total_discs)
        if isinstance(raw_total_discs, int) and raw_total_discs >= 1
        else None
    )
    raw_dur = getattr(song, "duration", None)
    duration_sec = int(raw_dur) if isinstance(raw_dur, (int, float)) and raw_dur >= 0 else None

    return TrackMetadata(
        id=str(getattr(song, "song_id", None) or uuid.uuid4().hex[:12]),
        title=str(getattr(song, "name", "Untitled")),
        artists=artists,
        album=str(getattr(song, "album_name", "") or ""),
        album_artist=str(getattr(song, "album_artist", "") or ""),
        year=year,
        track_number=track_number,
        total_tracks=total_tracks,
        disc_number=disc_number,
        total_discs=total_discs,
        genre=genres[0] if genres else "",
        label=str(getattr(song, "publisher", "") or ""),
        duration_sec=duration_sec,
        cover_url=getattr(song, "cover_url", None),
        source=source,
        source_url=str(getattr(song, "url", "") or ""),
        isrc=getattr(song, "isrc", None),
        lyrics_available=bool(getattr(song, "lyrics", None)),
    )


def _track_metadata_to_spotdl_song(meta: TrackMetadata) -> Any:
    """Build a spotdl Song object from TrackMetadata, avoiding redundant Song.from_url calls."""
    from spotdl.types.song import Song

    if meta.title and meta.artists:
        return Song.from_missing_data(
            name=meta.title,
            artists=list(meta.artists),
            artist=meta.artists[0],
            album_name=meta.album or meta.title,
            album_artist=meta.album_artist or meta.artists[0],
            year=meta.year,
            date=str(meta.year) if meta.year else None,
            track_number=meta.track_number,
            tracks_count=meta.total_tracks,
            disc_number=meta.disc_number or 1,
            disc_count=meta.total_discs or 1,
            duration=meta.duration_sec or 0,
            song_id=meta.id,
            url=meta.source_url,
            cover_url=meta.cover_url,
            isrc=meta.isrc,
            publisher=meta.label or None,
            genres=[meta.genre] if meta.genre else [],
        )
    return Song.from_url(meta.source_url)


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

        ensure_spotify_client()
        normalized_url = _normalize_spotify_url(cleaned, source)
        try:
            if source == SourceType.spotify_track:
                song = Song.from_url(normalized_url)
                return InspectResponse(
                    source=source,
                    collection_title=song.album_name or song.name,
                    tracks=[_song_to_track_metadata(song, source)],
                )
            if source == SourceType.spotify_album:
                album = Album.from_url(normalized_url, fetch_songs=False)
                songs = album.songs or [Song.from_url(u) for u in album.urls]
                return InspectResponse(
                    source=source,
                    collection_title=album.name,
                    tracks=[_song_to_track_metadata(s, source) for s in songs],
                )
            if source == SourceType.spotify_playlist:
                playlist = Playlist.from_url(normalized_url, fetch_songs=False)
                songs = playlist.songs or [Song.from_url(u) for u in playlist.urls]
                return InspectResponse(
                    source=source,
                    collection_title=playlist.name,
                    tracks=[_song_to_track_metadata(s, source) for s in songs],
                )
            artist = Artist.from_url(normalized_url, fetch_songs=False)
            songs = artist.songs or [Song.from_url(u) for u in artist.urls]
            return InspectResponse(
                source=source,
                collection_title=artist.name,
                tracks=[_song_to_track_metadata(s, source) for s in songs],
            )
        except KeyError as exc:
            raise RuntimeError(
                "Spotify did not return metadata for that link. "
                "Make sure the URL is valid and public, then try again."
            ) from exc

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


def _set_txxx(tags: ID3, desc: str, value: str) -> None:
    target_key = f"TXXX:{desc}"
    if target_key in tags:
        tags.delall(target_key)
    tags.add(TXXX(encoding=Encoding.UTF8, desc=desc, text=value))


def _apply_id3_frames(
    tags: ID3,
    meta: TrackMetadata,
    cover_bytes: Optional[bytes] = None,
    lyrics: Optional[str] = None,
    *,
    clear_empty: bool = False,
) -> None:
    """Write Picard-compatible ID3v2.4 frames shared by MP3 and WAVE containers."""
    artists_str = ", ".join(meta.artists) if meta.artists else ""
    tags.delall("TIT2")
    tags.add(TIT2(encoding=Encoding.UTF8, text=meta.title))
    if artists_str:
        tags.delall("TPE1")
        tags.add(TPE1(encoding=Encoding.UTF8, text=artists_str))
    elif clear_empty:
        tags.delall("TPE1")
    if meta.album_artist:
        tags.delall("TPE2")
        tags.add(TPE2(encoding=Encoding.UTF8, text=meta.album_artist))
    elif clear_empty:
        tags.delall("TPE2")
    if meta.album:
        tags.delall("TALB")
        tags.add(TALB(encoding=Encoding.UTF8, text=meta.album))
    elif clear_empty:
        tags.delall("TALB")
    if meta.year:
        tags.delall("TDRC")
        tags.add(TDRC(encoding=Encoding.UTF8, text=str(meta.year)))
    elif clear_empty:
        tags.delall("TDRC")
    if meta.track_number:
        tags.delall("TRCK")
        trck = f"{meta.track_number}/{meta.total_tracks}" if meta.total_tracks else str(meta.track_number)
        tags.add(TRCK(encoding=Encoding.UTF8, text=trck))
    elif clear_empty:
        tags.delall("TRCK")
    if meta.disc_number:
        tags.delall("TPOS")
        tpos = f"{meta.disc_number}/{meta.total_discs}" if meta.total_discs else str(meta.disc_number)
        tags.add(TPOS(encoding=Encoding.UTF8, text=tpos))
    if meta.genre:
        tags.delall("TCON")
        tags.add(TCON(encoding=Encoding.UTF8, text=meta.genre))
    elif clear_empty:
        tags.delall("TCON")
    if meta.label:
        tags.delall("TPUB")
        tags.add(TPUB(encoding=Encoding.UTF8, text=meta.label))
    elif clear_empty:
        tags.delall("TPUB")
    if meta.isrc:
        tags.delall("TSRC")
        tags.add(TSRC(encoding=Encoding.UTF8, text=meta.isrc))
    elif clear_empty:
        tags.delall("TSRC")
    if meta.musicbrainz_recording_id:
        tags.delall("UFID:http://musicbrainz.org")
        tags.add(
            UFID(
                owner="http://musicbrainz.org",
                data=meta.musicbrainz_recording_id.encode("ascii", errors="ignore"),
            )
        )
    if meta.musicbrainz_album_id:
        _set_txxx(tags, "MusicBrainz Album Id", meta.musicbrainz_album_id)
    if meta.musicbrainz_artist_id:
        _set_txxx(tags, "MusicBrainz Artist Id", meta.musicbrainz_artist_id)
    if meta.musicbrainz_release_group_id:
        _set_txxx(tags, "MusicBrainz Release Group Id", meta.musicbrainz_release_group_id)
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


def _apply_vorbis_tags(
    audio: Any,
    meta: TrackMetadata,
    artists_str: str,
    lyrics: Optional[str],
    *,
    clear_empty: bool = False,
) -> None:
    def _set_or_clear(key: str, val: Optional[str]) -> None:
        if val:
            audio[key] = val
        elif clear_empty and key in audio:
            del audio[key]

    audio["title"] = meta.title
    _set_or_clear("artist", artists_str)
    _set_or_clear("albumartist", meta.album_artist)
    _set_or_clear("album", meta.album)
    _set_or_clear("date", str(meta.year) if meta.year else "")
    _set_or_clear("tracknumber", str(meta.track_number) if meta.track_number else "")
    _set_or_clear("tracktotal", str(meta.total_tracks) if meta.total_tracks else "")
    if meta.disc_number:
        audio["discnumber"] = str(meta.disc_number)
    if meta.total_discs:
        audio["disctotal"] = str(meta.total_discs)
    _set_or_clear("genre", meta.genre)
    _set_or_clear("label", meta.label)
    _set_or_clear("organization", meta.label)
    _set_or_clear("isrc", meta.isrc)
    if meta.musicbrainz_recording_id:
        audio["musicbrainz_trackid"] = meta.musicbrainz_recording_id
    if meta.musicbrainz_album_id:
        audio["musicbrainz_albumid"] = meta.musicbrainz_album_id
    if meta.musicbrainz_artist_id:
        audio["musicbrainz_artistid"] = meta.musicbrainz_artist_id
    if meta.musicbrainz_release_group_id:
        audio["musicbrainz_releasegroupid"] = meta.musicbrainz_release_group_id
    if lyrics:
        audio["lyrics"] = lyrics


def embed_metadata(
    file_path: Path,
    meta: TrackMetadata,
    cover_bytes: Optional[bytes] = None,
    lyrics: Optional[str] = None,
    *,
    clear_empty: bool = False,
) -> None:
    """Embed Picard-compatible metadata, album art, ISRC, MBIDs, and lyrics via Mutagen."""
    ext = file_path.suffix.lower()
    artists_str = ", ".join(meta.artists) if meta.artists else ""

    if ext == ".flac":
        audio = FLAC(str(file_path))
        _apply_vorbis_tags(audio, meta, artists_str, lyrics, clear_empty=clear_empty)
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
        _apply_id3_frames(mp3.tags, meta, cover_bytes, lyrics, clear_empty=clear_empty)
        mp3.save(v2_version=4)
        return

    if ext in {".m4a", ".mp4"}:
        mp4 = MP4(str(file_path))
        if mp4.tags is None:
            mp4.add_tags()

        def _mp4_set_or_clear(key: str, val: Optional[Any]) -> None:
            if val is not None:
                mp4[key] = val
            elif clear_empty and key in mp4:
                del mp4[key]

        mp4["\xa9nam"] = [meta.title]
        _mp4_set_or_clear("\xa9ART", [artists_str] if artists_str else None)
        _mp4_set_or_clear("aART", [meta.album_artist] if meta.album_artist else None)
        _mp4_set_or_clear("\xa9alb", [meta.album] if meta.album else None)
        _mp4_set_or_clear("\xa9day", [str(meta.year)] if meta.year else None)
        _mp4_set_or_clear("trkn", [(meta.track_number, meta.total_tracks or 0)] if meta.track_number else None)
        if meta.disc_number:
            mp4["disk"] = [(meta.disc_number, meta.total_discs or 0)]
        _mp4_set_or_clear("\xa9gen", [meta.genre] if meta.genre else None)
        _mp4_set_or_clear("----:com.apple.iTunes:LABEL", [meta.label.encode("utf-8")] if meta.label else None)
        _mp4_set_or_clear("----:com.apple.iTunes:ISRC", [meta.isrc.encode("utf-8")] if meta.isrc else None)
        if meta.musicbrainz_recording_id:
            mp4["----:com.apple.iTunes:MusicBrainz Track Id"] = [
                meta.musicbrainz_recording_id.encode("utf-8")
            ]
        if meta.musicbrainz_album_id:
            mp4["----:com.apple.iTunes:MusicBrainz Album Id"] = [
                meta.musicbrainz_album_id.encode("utf-8")
            ]
        if meta.musicbrainz_artist_id:
            mp4["----:com.apple.iTunes:MusicBrainz Artist Id"] = [
                meta.musicbrainz_artist_id.encode("utf-8")
            ]
        if meta.musicbrainz_release_group_id:
            mp4["----:com.apple.iTunes:MusicBrainz Release Group Id"] = [
                meta.musicbrainz_release_group_id.encode("utf-8")
            ]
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
        _apply_vorbis_tags(opus, meta, artists_str, lyrics, clear_empty=clear_empty)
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
        _apply_id3_frames(wav.tags, meta, cover_bytes, lyrics, clear_empty=clear_empty)
        wav.save()
        return

    raise ValueError(f"Unsupported audio format for metadata embedding: {ext}")


def _split_artists(raw_values: Any) -> list[str]:
    if not raw_values:
        return []
    items = raw_values if isinstance(raw_values, (list, tuple)) else [raw_values]
    artists: list[str] = []
    for item in items:
        text = str(item).strip()
        if not text:
            continue
        if len(items) == 1 and "," in text:
            artists.extend(part.strip() for part in text.split(",") if part.strip())
        else:
            artists.append(text)
    return artists


def _parse_track_number(raw: Any) -> Optional[int]:
    if raw is None:
        return None
    if isinstance(raw, (list, tuple)):
        if not raw:
            return None
        first = raw[0]
        if isinstance(first, (list, tuple)):
            first = first[0] if first else None
        raw = first
    if raw is None:
        return None
    text = str(raw).strip().split("/")[0].strip()
    try:
        num = int(text)
        return num if num >= 1 else None
    except ValueError:
        return None


def _first_text(tags: Any, key: str) -> str:
    if tags is None:
        return ""
    try:
        val = tags.get(key)
    except Exception:  # noqa: BLE001
        return ""
    if val is None:
        return ""
    if isinstance(val, (list, tuple)):
        return str(val[0]).strip() if val else ""
    if hasattr(val, "text"):
        txt = val.text
        if isinstance(txt, (list, tuple)):
            return str(txt[0]).strip() if txt else ""
        return str(txt).strip()
    return str(val).strip()


def _parse_pair(raw: Any) -> tuple[Optional[int], Optional[int]]:
    if raw is None:
        return None, None
    if isinstance(raw, (list, tuple)):
        if not raw:
            return None, None
        first = raw[0]
        if isinstance(first, (list, tuple)):
            num = int(first[0]) if len(first) > 0 and first[0] else None
            tot = int(first[1]) if len(first) > 1 and first[1] else None
            return (num if num and num >= 1 else None), (tot if tot and tot >= 1 else None)
        raw = first
    text = str(raw).strip()
    if not text:
        return None, None
    parts = text.split("/", 1)
    try:
        num = int(parts[0].strip())
        num_val = num if num >= 1 else None
    except ValueError:
        num_val = None
    tot_val: Optional[int] = None
    if len(parts) == 2:
        try:
            tot = int(parts[1].strip())
            tot_val = tot if tot >= 1 else None
        except ValueError:
            tot_val = None
    return num_val, tot_val


def _decode_mp4_freeform(tags: Any, key: str) -> Optional[str]:
    if not tags:
        return None
    raw = tags.get(key)
    if not raw:
        return None
    first = raw[0]
    if isinstance(first, (bytes, bytearray)):
        return first.decode("utf-8", errors="ignore").strip() or None
    return str(first).strip() or None


def _extract_id3_tags(tags: ID3) -> dict[str, Any]:
    uslt_text = ""
    has_cover = False
    mb_rec_id: Optional[str] = None
    for key in tags.keys():
        if key.startswith("APIC"):
            has_cover = True
        elif key.startswith("USLT") and not uslt_text:
            frame = tags.get(key)
            if frame is not None and getattr(frame, "text", None):
                uslt_text = str(frame.text)
        elif key.startswith("UFID"):
            frame = tags.get(key)
            if frame is not None and getattr(frame, "owner", "") == "http://musicbrainz.org":
                data = getattr(frame, "data", b"")
                mb_rec_id = data.decode("ascii", errors="ignore").strip() or None

    artist_frame = tags.get("TPE1")
    artists = _split_artists(getattr(artist_frame, "text", None) if artist_frame else None)
    track_num, total_tracks = _parse_pair(_first_text(tags, "TRCK"))
    disc_num, total_discs = _parse_pair(_first_text(tags, "TPOS"))
    return {
        "title": _first_text(tags, "TIT2"),
        "artists": artists,
        "album_artist": _first_text(tags, "TPE2"),
        "album": _first_text(tags, "TALB"),
        "year": _extract_year(_first_text(tags, "TDRC")),
        "track_number": track_num,
        "total_tracks": total_tracks,
        "disc_number": disc_num,
        "total_discs": total_discs,
        "genre": _first_text(tags, "TCON"),
        "label": _first_text(tags, "TPUB"),
        "isrc": _first_text(tags, "TSRC") or None,
        "musicbrainz_recording_id": mb_rec_id,
        "musicbrainz_album_id": _first_text(tags, "TXXX:MusicBrainz Album Id") or None,
        "musicbrainz_artist_id": _first_text(tags, "TXXX:MusicBrainz Artist Id") or None,
        "musicbrainz_release_group_id": _first_text(tags, "TXXX:MusicBrainz Release Group Id")
        or None,
        "has_cover": has_cover,
        "lyrics": uslt_text,
    }


def _extract_vorbis_tags(audio: Any, has_cover: bool) -> dict[str, Any]:
    return {
        "title": _first_text(audio, "title"),
        "artists": _split_artists(audio.get("artist")),
        "album_artist": _first_text(audio, "albumartist"),
        "album": _first_text(audio, "album"),
        "year": _extract_year(_first_text(audio, "date")),
        "track_number": _parse_track_number(audio.get("tracknumber")),
        "total_tracks": _parse_track_number(audio.get("tracktotal")),
        "disc_number": _parse_track_number(audio.get("discnumber")),
        "total_discs": _parse_track_number(audio.get("disctotal")),
        "genre": _first_text(audio, "genre"),
        "label": _first_text(audio, "label") or _first_text(audio, "organization"),
        "isrc": _first_text(audio, "isrc") or None,
        "musicbrainz_recording_id": _first_text(audio, "musicbrainz_trackid") or None,
        "musicbrainz_album_id": _first_text(audio, "musicbrainz_albumid") or None,
        "musicbrainz_artist_id": _first_text(audio, "musicbrainz_artistid") or None,
        "musicbrainz_release_group_id": _first_text(audio, "musicbrainz_releasegroupid") or None,
        "has_cover": has_cover,
        "lyrics": _first_text(audio, "lyrics"),
    }


def read_embedded_tags(file_path: Path) -> AudioTagsResponse:
    """Read embedded Picard/Mutagen metadata tags and technical audio properties from disk."""
    if not file_path.exists():
        raise FileNotFoundError(f"Audio file not found: {file_path}")

    ext = file_path.suffix.lower()
    if ext not in {".flac", ".mp3", ".m4a", ".mp4", ".opus", ".wav"}:
        raise ValueError(f"Unsupported audio format for tag inspection: {ext}")

    file_size_bytes = file_path.stat().st_size
    info: Any = None
    parsed: dict[str, Any] = {
        "title": "",
        "artists": [],
        "album_artist": "",
        "album": "",
        "year": None,
        "track_number": None,
        "total_tracks": None,
        "disc_number": None,
        "total_discs": None,
        "genre": "",
        "label": "",
        "isrc": None,
        "musicbrainz_recording_id": None,
        "musicbrainz_album_id": None,
        "musicbrainz_artist_id": None,
        "musicbrainz_release_group_id": None,
        "has_cover": False,
        "lyrics": "",
    }
    sample_rate: Optional[int] = None
    channels: Optional[int] = None
    bits_per_sample: Optional[int] = None
    bitrate_kbps: Optional[int] = None
    duration_sec: Optional[float] = None

    if ext == ".flac":
        audio = FLAC(str(file_path))
        info = audio.info
        parsed = _extract_vorbis_tags(audio, bool(getattr(audio, "pictures", None)))
    elif ext == ".mp3":
        mp3 = MP3(str(file_path), ID3=ID3)
        info = mp3.info
        if isinstance(mp3.tags, ID3):
            parsed = _extract_id3_tags(mp3.tags)
    elif ext in {".m4a", ".mp4"}:
        mp4 = MP4(str(file_path))
        info = mp4.info
        track_num, total_tracks = _parse_pair(mp4.tags.get("trkn") if mp4.tags else None)
        disc_num, total_discs = _parse_pair(mp4.tags.get("disk") if mp4.tags else None)
        parsed = {
            "title": _first_text(mp4.tags, "\xa9nam"),
            "artists": _split_artists(mp4.tags.get("\xa9ART") if mp4.tags else None),
            "album_artist": _first_text(mp4.tags, "aART"),
            "album": _first_text(mp4.tags, "\xa9alb"),
            "year": _extract_year(_first_text(mp4.tags, "\xa9day")),
            "track_number": track_num,
            "total_tracks": total_tracks,
            "disc_number": disc_num,
            "total_discs": total_discs,
            "genre": _first_text(mp4.tags, "\xa9gen"),
            "label": _decode_mp4_freeform(mp4.tags, "----:com.apple.iTunes:LABEL") or "",
            "isrc": _decode_mp4_freeform(mp4.tags, "----:com.apple.iTunes:ISRC"),
            "musicbrainz_recording_id": _decode_mp4_freeform(
                mp4.tags, "----:com.apple.iTunes:MusicBrainz Track Id"
            ),
            "musicbrainz_album_id": _decode_mp4_freeform(
                mp4.tags, "----:com.apple.iTunes:MusicBrainz Album Id"
            ),
            "musicbrainz_artist_id": _decode_mp4_freeform(
                mp4.tags, "----:com.apple.iTunes:MusicBrainz Artist Id"
            ),
            "musicbrainz_release_group_id": _decode_mp4_freeform(
                mp4.tags, "----:com.apple.iTunes:MusicBrainz Release Group Id"
            ),
            "has_cover": bool(mp4.tags and mp4.tags.get("covr")),
            "lyrics": _first_text(mp4.tags, "\xa9lyr"),
        }
    elif ext == ".opus":
        opus = OggOpus(str(file_path))
        info = opus.info
        parsed = _extract_vorbis_tags(opus, bool(opus.get("metadata_block_picture")))
        sample_rate = 48000
    elif ext == ".wav":
        wav = WAVE(str(file_path))
        info = wav.info
        if isinstance(wav.tags, ID3):
            parsed = _extract_id3_tags(wav.tags)

    if info is not None:
        raw_sr = getattr(info, "sample_rate", None)
        if isinstance(raw_sr, (int, float)) and raw_sr > 0:
            sample_rate = int(raw_sr)
        raw_ch = getattr(info, "channels", None)
        if isinstance(raw_ch, (int, float)) and raw_ch > 0:
            channels = int(raw_ch)
        raw_bps = getattr(info, "bits_per_sample", None)
        if isinstance(raw_bps, (int, float)) and raw_bps > 0:
            bits_per_sample = int(raw_bps)
        raw_br = getattr(info, "bitrate", None)
        if isinstance(raw_br, (int, float)) and raw_br > 0:
            bitrate_kbps = int(raw_br // 1000)
        raw_len = getattr(info, "length", None)
        if isinstance(raw_len, (int, float)) and raw_len >= 0:
            duration_sec = round(float(raw_len), 2)

    lyrics_text = str(parsed.get("lyrics") or "")
    return AudioTagsResponse(
        title=parsed["title"],
        artists=parsed["artists"],
        album_artist=parsed.get("album_artist", ""),
        album=parsed["album"],
        year=parsed["year"],
        track_number=parsed["track_number"],
        total_tracks=parsed.get("total_tracks"),
        disc_number=parsed.get("disc_number"),
        total_discs=parsed.get("total_discs"),
        genre=parsed["genre"],
        label=parsed.get("label", ""),
        isrc=parsed["isrc"],
        musicbrainz_recording_id=parsed.get("musicbrainz_recording_id"),
        musicbrainz_album_id=parsed.get("musicbrainz_album_id"),
        musicbrainz_artist_id=parsed.get("musicbrainz_artist_id"),
        musicbrainz_release_group_id=parsed.get("musicbrainz_release_group_id"),
        has_cover=bool(parsed["has_cover"]),
        has_lyrics=bool(lyrics_text),
        lyrics_preview=lyrics_text[:600] if lyrics_text else None,
        format=ext.lstrip("."),
        sample_rate=sample_rate,
        channels=channels,
        bits_per_sample=bits_per_sample,
        bitrate_kbps=bitrate_kbps,
        duration_sec=duration_sec,
        file_size_bytes=file_size_bytes,
        file_path=str(file_path),
    )


def read_embedded_cover(file_path: Path) -> Optional[tuple[bytes, str]]:
    """Extract raw embedded cover artwork bytes and MIME type from an audio file."""
    if not file_path.exists():
        return None
    ext = file_path.suffix.lower()
    try:
        if ext == ".flac":
            audio = FLAC(str(file_path))
            if audio.pictures:
                pic = audio.pictures[0]
                if pic.data:
                    return bytes(pic.data), (pic.mime or _guess_image_mime(bytes(pic.data)))
            return None

        if ext in {".mp3", ".wav"}:
            if ext == ".mp3":
                mp3 = MP3(str(file_path), ID3=ID3)
                tags = mp3.tags
            else:
                wav = WAVE(str(file_path))
                tags = wav.tags
            if isinstance(tags, ID3):
                for key in tags.keys():
                    if key.startswith("APIC"):
                        frame = tags.get(key)
                        data = getattr(frame, "data", None)
                        if data:
                            mime = getattr(frame, "mime", None) or _guess_image_mime(bytes(data))
                            return bytes(data), mime
            return None

        if ext in {".m4a", ".mp4"}:
            mp4 = MP4(str(file_path))
            covers = mp4.tags.get("covr") if mp4.tags else None
            if covers:
                raw = covers[0]
                data = bytes(raw)
                img_fmt = getattr(raw, "imageformat", None)
                mime = "image/png" if img_fmt == MP4Cover.FORMAT_PNG else _guess_image_mime(data)
                return data, mime
            return None

        if ext == ".opus":
            import base64

            opus = OggOpus(str(file_path))
            encoded_list = opus.get("metadata_block_picture")
            if encoded_list:
                pic = Picture(base64.b64decode(encoded_list[0]))
                if pic.data:
                    return bytes(pic.data), (pic.mime or _guess_image_mime(bytes(pic.data)))
            return None
    except Exception as exc:  # noqa: BLE001
        logger.debug("Could not read embedded cover from %s: %s", file_path, exc)
    return None


def read_embedded_lyrics(file_path: Path) -> Optional[str]:
    """Return full (untruncated) embedded lyrics text from an audio file, if present."""
    if not file_path.exists():
        return None
    ext = file_path.suffix.lower()
    try:
        if ext == ".flac":
            return _first_text(FLAC(str(file_path)), "lyrics") or None
        if ext == ".mp3":
            mp3 = MP3(str(file_path), ID3=ID3)
            if isinstance(mp3.tags, ID3):
                return _extract_id3_tags(mp3.tags).get("lyrics") or None
            return None
        if ext in {".m4a", ".mp4"}:
            mp4 = MP4(str(file_path))
            return _first_text(mp4.tags, "\xa9lyr") or None
        if ext == ".opus":
            return _first_text(OggOpus(str(file_path)), "lyrics") or None
        if ext == ".wav":
            wav = WAVE(str(file_path))
            if isinstance(wav.tags, ID3):
                return _extract_id3_tags(wav.tags).get("lyrics") or None
            return None
    except Exception as exc:  # noqa: BLE001
        logger.debug("Could not read embedded lyrics from %s: %s", file_path, exc)
    return None


def _normalize_audio_file(file_path: Path, ffmpeg_path: str) -> None:
    """Apply EBU R128 loudness normalization (-14 LUFS) atomically via FFmpeg."""
    tmp_out = file_path.with_name(f".{file_path.stem}.norm_{uuid.uuid4().hex[:6]}{file_path.suffix}")
    try:
        subprocess.run(
            [
                ffmpeg_path,
                "-y",
                "-i",
                str(file_path),
                "-af",
                "loudnorm=I=-14:TP=-1.5:LRA=11",
                str(tmp_out),
            ],
            check=True,
            capture_output=True,
            timeout=120,
        )
        if tmp_out.exists() and tmp_out.stat().st_size > 0:
            tmp_out.replace(file_path)
    except Exception:
        if tmp_out.exists():
            try:
                tmp_out.unlink()
            except OSError:
                pass
        raise


_MAX_COVER_BYTES = 10 * 1024 * 1024  # 10 MB safety cap


def is_safe_public_http_url(url: str) -> bool:
    """Return True only for public http/https URLs (blocks SSRF to loopback/private/link-local)."""
    if not url:
        return False
    try:
        parsed = urlparse(url.strip())
    except ValueError:
        return False
    if parsed.scheme not in {"http", "https"}:
        return False
    host = (parsed.hostname or "").lower().rstrip(".")
    if not host:
        return False
    if host == "localhost" or host.endswith(".localhost") or host.endswith(".local"):
        return False
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return True
    return not (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def _fetch_cover_bytes(cover_url: Optional[str]) -> Optional[bytes]:
    if not cover_url or not is_safe_public_http_url(cover_url):
        if cover_url:
            logger.warning("Blocked unsafe cover art URL: %s", cover_url)
        return None
    with _COVER_CACHE_LOCK:
        cached = _COVER_CACHE.get(cover_url)
        if cached is not None:
            return cached
    try:
        with requests.get(cover_url, timeout=15, stream=True) as resp:
            resp.raise_for_status()
            chunks: list[bytes] = []
            total = 0
            for chunk in resp.iter_content(chunk_size=65536):
                if not chunk:
                    continue
                total += len(chunk)
                if total > _MAX_COVER_BYTES:
                    logger.warning("Cover art exceeded %d byte limit: %s", _MAX_COVER_BYTES, cover_url)
                    return None
                chunks.append(chunk)
            data = b"".join(chunks) if chunks else None
            if data:
                with _COVER_CACHE_LOCK:
                    if len(_COVER_CACHE) >= _COVER_CACHE_MAX_ENTRIES:
                        oldest_key = next(iter(_COVER_CACHE))
                        _COVER_CACHE.pop(oldest_key, None)
                    _COVER_CACHE[cover_url] = data
            return data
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


def update_history_paths(path_map: dict[str, str]) -> int:
    """Rewrite history file_path entries after tracks are moved between folders."""
    if not path_map:
        return 0
    normalized = {str(Path(k).resolve(strict=False)): v for k, v in path_map.items()}
    entries = load_history()
    updated = 0
    for entry in entries:
        if not entry.file_path:
            continue
        key = str(Path(entry.file_path).resolve(strict=False))
        if key in normalized:
            entry.file_path = normalized[key]
            entry.output_filename = Path(normalized[key]).name
            updated += 1
    if updated:
        _save_history(entries)
    return updated


class _JobCancelledError(Exception):
    """Internal signal raised when a user cancels an active download job."""


class DownloadManager:
    """Manages asynchronous background audio download and tagging jobs."""

    def __init__(self, base_dir: Optional[Path] = None) -> None:
        self.base_dir = base_dir or default_library_dir()
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self._jobs: dict[str, JobStatus] = {}
        self._requests: dict[str, DownloadRequest] = {}
        self._cancelled: set[str] = set()
        self._paused: set[str] = set()
        self._pause_events: dict[str, threading.Event] = {}
        self._pause_prev_status: dict[str, JobStage] = {}
        self._files: dict[str, Path] = {}
        self._job_dirs: dict[str, Path] = {}
        self._job_sizes: dict[str, int] = {}
        self._job_failed_counts: dict[str, int] = {}
        self._job_failed_tracks: dict[str, list[TrackMetadata]] = {}
        self._job_start_times: dict[str, float] = {}
        self._state_lock = threading.Lock()
        self._executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="needledrop")

    def set_base_dir(self, path: str) -> Path:
        """Update the target download folder if non-empty."""
        target = Path(path).expanduser() if path.strip() else default_library_dir()
        target.mkdir(parents=True, exist_ok=True)
        self.base_dir = target
        return target

    def get_job(self, job_id: str) -> Optional[JobStatus]:
        with self._state_lock:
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
        ev = threading.Event()
        ev.set()
        with self._state_lock:
            self._jobs[job_id] = status
            self._requests[job_id] = req
            self._pause_events[job_id] = ev

        loop = asyncio.get_running_loop()
        loop.create_task(self._run_job(job_id, req))
        return status

    def pause_job(self, job_id: str) -> Optional[JobStatus]:
        """Pause an active download job between chunks/tracks."""
        with self._state_lock:
            job = self._jobs.get(job_id)
            if job is None:
                return None
            if job.status in {"queued", "fetching", "converting", "tagging"}:
                self._pause_prev_status[job_id] = job.status
                self._paused.add(job_id)
                ev = self._pause_events.setdefault(job_id, threading.Event())
                ev.clear()
                updated = job.model_copy(update={"status": "paused", "eta_seconds": None})
                self._jobs[job_id] = updated
                return updated
            return job

    def resume_job(self, job_id: str) -> Optional[JobStatus]:
        """Resume a paused download job."""
        with self._state_lock:
            job = self._jobs.get(job_id)
            if job is None:
                return None
            if job.status == "paused":
                self._paused.discard(job_id)
                ev = self._pause_events.setdefault(job_id, threading.Event())
                ev.set()
                prev: JobStage = self._pause_prev_status.pop(job_id, "fetching")
                updated = job.model_copy(update={"status": prev})
                self._jobs[job_id] = updated
                return updated
            return job

    def cancel_job(self, job_id: str) -> Optional[JobStatus]:
        """Request cancellation of a queued, active, or paused download job."""
        with self._state_lock:
            job = self._jobs.get(job_id)
            if job is None:
                return None
            if job.status in {"queued", "fetching", "converting", "tagging", "paused"}:
                self._cancelled.add(job_id)
                self._paused.discard(job_id)
                self._pause_prev_status.pop(job_id, None)
                ev = self._pause_events.get(job_id)
                if ev is not None:
                    ev.set()
                updated = job.model_copy(
                    update={"status": "cancelled", "eta_seconds": None, "error": "Cancelled by user"}
                )
                self._jobs[job_id] = updated
                return updated
            return job

    def retry_job(self, job_id: str, *, failed_only: bool = False) -> Optional[JobStatus]:
        """Re-enqueue a previously submitted download request (or only its failed tracks)."""
        with self._state_lock:
            req = self._requests.get(job_id)
            failed_tracks = list(self._job_failed_tracks.get(job_id, []))
        if req is None:
            return None
        if failed_only and failed_tracks:
            req = req.model_copy(update={"tracks": failed_tracks})
        return self.enqueue(req)

    def _wait_if_paused(self, job_id: Optional[str]) -> None:
        if not job_id:
            return
        while True:
            if job_id in self._cancelled:
                raise _JobCancelledError()
            if job_id not in self._paused:
                return
            ev = self._pause_events.get(job_id)
            if ev is None:
                time.sleep(0.2)
            else:
                ev.wait(timeout=0.2)

    def _update(self, job_id: str, **kwargs: Any) -> None:
        with self._state_lock:
            job = self._jobs.get(job_id)
            if job is None:
                return
            if job_id in self._cancelled and kwargs.get("status") != "cancelled":
                return
            if job_id in self._paused and kwargs.get("status") in {
                "queued",
                "fetching",
                "converting",
                "tagging",
            }:
                # Keep displayed status paused while saving the latest stage to restore on resume
                self._pause_prev_status[job_id] = kwargs["status"]
                kwargs = {k: v for k, v in kwargs.items() if k != "status"}
            updated = job.model_copy(update=kwargs)
            self._jobs[job_id] = updated

    async def _run_job(self, job_id: str, req: DownloadRequest) -> None:
        loop = asyncio.get_running_loop()
        try:
            output_path = await loop.run_in_executor(
                self._executor, self._execute_sync, job_id, req
            )
            if job_id in self._cancelled:
                return
            self._files[job_id] = output_path
            size_bytes = self._job_sizes.get(job_id, output_path.stat().st_size)
            failed_count = self._job_failed_counts.get(job_id, 0)
            succeeded_count = max(0, len(req.tracks) - failed_count)
            target_dir = self._job_dirs.get(job_id, output_path.parent)
            self._update(
                job_id,
                status="completed",
                progress=100,
                completed_tracks=succeeded_count,
                failed_tracks=failed_count,
                output_filename=output_path.name,
                file_path=str(output_path),
                download_dir=str(target_dir),
                file_size_bytes=size_bytes,
                eta_seconds=None,
                error=None,
            )

            # Record completed download in persistent history
            primary = req.tracks[0]
            append_history(
                HistoryEntry(
                    id=job_id,
                    title=(
                        f"{succeeded_count} tracks ({primary.album or primary.title})"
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
        except _JobCancelledError:
            logger.info("Download job %s cancelled by user", job_id)
        except Exception as exc:  # noqa: BLE001
            if job_id in self._cancelled:
                return
            logger.exception("Download job %s failed", job_id)
            self._update(
                job_id,
                status="error",
                eta_seconds=None,
                error=str(exc) or "Download failed. Please check the URL and try again.",
            )

    def _process_single_track(
        self,
        job_id: str,
        idx: int,
        total: int,
        meta: TrackMetadata,
        req: DownloadRequest,
        ffmpeg_path: str,
        job_dir: Path,
        progress_state: dict[str, int],
    ) -> Path:
        self._wait_if_paused(job_id)

        stem = render_output_stem(req.output_template, meta)
        track_dir = resolve_track_dir(
            job_dir,
            req.folder_structure,
            meta,
            collection_folder=req.collection_folder,
        )
        existing = track_dir / f"{stem}.{req.format.value}"

        if req.skip_existing and existing.exists() and existing.stat().st_size > 0:
            with self._state_lock:
                progress_state["done"] += 1
                done = progress_state["done"]
                pct = min(98, int((done / total) * 100))
            self._update(
                job_id,
                status="tagging",
                progress=pct,
                current_track=f"{meta.title} (existing)",
                completed_tracks=done,
            )
            return existing

        with self._state_lock:
            done_so_far = progress_state["done"]
            start_pct = min(95, int(((done_so_far + 0.15) / total) * 100))
        self._update(
            job_id,
            status="fetching",
            progress=start_pct,
            current_track=meta.title,
            completed_tracks=done_so_far,
        )

        # Prefetch cover art & lyrics concurrently with audio download to shorten per-track latency.
        prefetch_pool: Optional[ThreadPoolExecutor] = None
        cover_future = None
        lyrics_future = None
        need_lyrics = req.embed_lyrics or req.save_lrc_file
        if req.embed_cover or need_lyrics:
            prefetch_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="nd-meta")
            if req.embed_cover and meta.cover_url:
                cover_future = prefetch_pool.submit(_fetch_cover_bytes, meta.cover_url)
            if need_lyrics:
                lyrics_future = prefetch_pool.submit(_fetch_lyrics, meta)

        try:
            def _on_converting() -> None:
                with self._state_lock:
                    cur_done = progress_state["done"]
                    conv_pct = min(95, int(((cur_done + 0.65) / total) * 100))
                self._update(job_id, status="converting", progress=conv_pct)

            audio_file = self._download_single_track(
                meta=meta,
                dest_dir=track_dir,
                stem=stem,
                fmt=req.format,
                bitrate=req.bitrate,
                ffmpeg_path=ffmpeg_path,
                on_converting=_on_converting,
                job_id=job_id,
            )

            self._wait_if_paused(job_id)

            if req.normalize_audio:
                with self._state_lock:
                    cur_done = progress_state["done"]
                    norm_pct = min(96, int(((cur_done + 0.78) / total) * 100))
                self._update(
                    job_id,
                    status="converting",
                    progress=norm_pct,
                    current_track=meta.title,
                )
                _normalize_audio_file(audio_file, ffmpeg_path)

            self._wait_if_paused(job_id)

            with self._state_lock:
                cur_done = progress_state["done"]
                tag_pct = min(98, int(((cur_done + 0.85) / total) * 100))
            self._update(
                job_id,
                status="tagging",
                progress=tag_pct,
                current_track=meta.title,
            )

            if req.enrich_musicbrainz:
                from needledrop.metadata import PicardMetadataEnricher

                enriched = PicardMetadataEnricher().enrich(meta)
                if enriched.matched:
                    meta = enriched.track

            cover_bytes = None
            if req.embed_cover:
                if cover_future is not None:
                    try:
                        cover_bytes = cover_future.result(timeout=15)
                    except Exception:  # noqa: BLE001
                        cover_bytes = None
                elif meta.cover_url:
                    cover_bytes = _fetch_cover_bytes(meta.cover_url)

            lyrics = None
            if need_lyrics:
                if lyrics_future is not None:
                    try:
                        lyrics = lyrics_future.result(timeout=15)
                    except Exception:  # noqa: BLE001
                        lyrics = None
                else:
                    lyrics = _fetch_lyrics(meta)

            embed_metadata(
                audio_file,
                meta,
                cover_bytes=cover_bytes if req.embed_cover else None,
                lyrics=lyrics if req.embed_lyrics else None,
            )
            if req.save_lrc_file and lyrics:
                lrc_path = audio_file.with_suffix(".lrc")
                lrc_path.write_text(lyrics, encoding="utf-8")

            try:
                from needledrop.library import apply_rules_to_downloaded_file

                audio_file = apply_rules_to_downloaded_file(
                    self.base_dir, audio_file, meta, req.format
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Could not apply folder rules to %s: %s", audio_file, exc)

            with self._state_lock:
                progress_state["done"] += 1
                done = progress_state["done"]
                done_pct = min(99, int((done / total) * 100))
                started = self._job_start_times.get(job_id)
                eta_seconds: Optional[int] = None
                if started is not None and 0 < done < total:
                    elapsed = max(0.01, time.monotonic() - started)
                    eta_seconds = max(1, int((elapsed / done) * (total - done)))
            self._update(
                job_id,
                progress=done_pct,
                current_track=meta.title,
                completed_tracks=done,
                eta_seconds=eta_seconds,
            )
            return audio_file
        finally:
            if prefetch_pool is not None:
                prefetch_pool.shutdown(wait=False, cancel_futures=True)

    def _execute_sync(self, job_id: str, req: DownloadRequest) -> Path:
        ffmpeg_path, _ = resolve_ffmpeg_path()
        if not ffmpeg_path:
            raise RuntimeError(
                "FFmpeg was not found (neither system nor bundled). Reinstall NeedleDrop or install FFmpeg."
            )

        from spotdl.utils.deno import get_deno_path

        if get_deno_path() is None:
            self._update(
                job_id,
                status="fetching",
                current_track="Preparing YouTube audio engine (one-time)...",
            )
        ensure_deno_runtime(auto_download=True)

        self.base_dir.mkdir(parents=True, exist_ok=True)
        total = len(req.tracks)
        job_dir = self.base_dir
        progress_state = {"done": 0}
        produced_files: list[Path] = []
        errors: list[BaseException] = []
        failed_tracks_meta: list[TrackMetadata] = []
        with self._state_lock:
            self._job_start_times[job_id] = time.monotonic()

        workers = min(max(1, req.concurrent_downloads), total)
        if workers == 1 or total == 1:
            for idx, meta in enumerate(req.tracks):
                try:
                    out = self._process_single_track(
                        job_id, idx, total, meta, req, ffmpeg_path, job_dir, progress_state
                    )
                    produced_files.append(out)
                except _JobCancelledError:
                    raise
                except Exception as exc:  # noqa: BLE001
                    if total == 1:
                        raise
                    logger.warning("Track '%s' failed (%s); continuing batch.", meta.title, exc)
                    errors.append(exc)
                    failed_tracks_meta.append(meta)
        else:
            ordered_results: dict[int, Path] = {}
            with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="nd-track") as pool:
                future_map = {
                    pool.submit(
                        self._process_single_track,
                        job_id,
                        idx,
                        total,
                        meta,
                        req,
                        ffmpeg_path,
                        job_dir,
                        progress_state,
                    ): (idx, meta)
                    for idx, meta in enumerate(req.tracks)
                }
                for fut in as_completed(future_map):
                    idx, meta = future_map[fut]
                    try:
                        ordered_results[idx] = fut.result()
                    except _JobCancelledError:
                        pool.shutdown(wait=False, cancel_futures=True)
                        raise
                    except Exception as exc:  # noqa: BLE001
                        logger.warning(
                            "Track '%s' failed (%s); continuing batch.", meta.title, exc
                        )
                        errors.append(exc)
                        failed_tracks_meta.append(meta)
            produced_files = [ordered_results[i] for i in sorted(ordered_results)]

        if not produced_files:
            if errors:
                raise RuntimeError(str(errors[0]))
            raise RuntimeError("No audio tracks were downloaded.")

        with self._state_lock:
            self._job_failed_counts[job_id] = len(errors)
            self._job_failed_tracks[job_id] = failed_tracks_meta
            self._job_sizes[job_id] = sum(p.stat().st_size for p in produced_files if p.exists())
            self._job_dirs[job_id] = produced_files[0].parent
        if len(produced_files) == 1:
            return produced_files[0]

        if os.environ.get("NEEDLEDROP_DESKTOP_MODE") == "1":
            return produced_files[0]

        bundle_dir = get_app_paths().cache_dir / "bundles"
        bundle_dir.mkdir(parents=True, exist_ok=True)
        zip_path = bundle_dir / f"NeedleDrop_{len(produced_files)}_tracks_{job_id[:6]}.zip"
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_STORED) as zf:
            for item in produced_files:
                try:
                    arcname = item.relative_to(job_dir).as_posix()
                except ValueError:
                    arcname = item.name
                zf.write(item, arcname=arcname)
                lrc_item = item.with_suffix(".lrc")
                if req.save_lrc_file and lrc_item.exists():
                    try:
                        lrc_arcname = lrc_item.relative_to(job_dir).as_posix()
                    except ValueError:
                        lrc_arcname = lrc_item.name
                    zf.write(lrc_item, arcname=lrc_arcname)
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
        job_id: Optional[str] = None,
    ) -> Path:
        self._wait_if_paused(job_id)
        js_opts = ensure_deno_runtime(auto_download=True)
        is_spotify = meta.source.value.startswith("spotify")

        if is_spotify and meta.source_url:
            from spotdl.download.downloader import Downloader

            ensure_spotify_client()
            song = _track_metadata_to_spotdl_song(meta)
            downloader_opts: dict[str, Any] = {
                "format": fmt.value,
                "output": str(dest_dir / f"{stem}.{{output-ext}}"),
                "simple_tui": True,
                "ffmpeg": ffmpeg_path,
                "lyrics_providers": [],
                "audio_providers": ["youtube-music", "youtube"],
                "overwrite": "force",
                "threads": 1,
            }
            if bitrate and bitrate != "auto":
                downloader_opts["bitrate"] = bitrate
            elif fmt == AudioFormat.mp3:
                downloader_opts["bitrate"] = "320k"

            for attempt in range(2):
                self._wait_if_paused(job_id)
                downloader = Downloader(downloader_opts)  # type: ignore[arg-type]
                try:
                    on_converting()
                    _, path = downloader.download_song(song)
                    if path is not None and Path(path).exists():
                        return Path(path)
                    logger.warning(
                        "spotDL returned no file for '%s' (attempt %d).",
                        meta.title,
                        attempt + 1,
                    )
                except _JobCancelledError:
                    raise
                except Exception as exc:  # noqa: BLE001
                    if job_id and job_id in self._cancelled:
                        raise _JobCancelledError() from exc
                    logger.warning(
                        "spotDL failed for '%s' on attempt %d (%s).",
                        meta.title,
                        attempt + 1,
                        exc,
                    )
                finally:
                    loop = getattr(downloader, "loop", None)
                    if loop is not None and not loop.is_running() and not loop.is_closed():
                        loop.close()
                if attempt == 0:
                    time.sleep(0.5)

            logger.warning("Falling back to yt-dlp search for '%s'.", meta.title)

        self._wait_if_paused(job_id)
        import yt_dlp

        if is_spotify or not meta.source_url:
            target_url = f"ytsearch1:{' '.join(meta.artists)} {meta.title}".strip()
        else:
            target_url = meta.source_url

        if fmt in {AudioFormat.m4a, AudioFormat.aac}:
            format_selector = "bestaudio[ext=m4a]/bestaudio/best"
        else:
            format_selector = "bestaudio[acodec^=opus]/bestaudio[ext=m4a]/bestaudio/best"

        out_tmpl = str(dest_dir / f"{stem}.%(ext)s")
        postprocessor: dict[str, Any] = {
            "key": "FFmpegExtractAudio",
            "preferredcodec": fmt.value,
        }
        if fmt == AudioFormat.mp3:
            postprocessor["preferredquality"] = (
                "320" if bitrate == "auto" else bitrate.replace("k", "")
            )
        elif fmt == AudioFormat.opus:
            postprocessor["preferredquality"] = (
                "192" if bitrate == "auto" else bitrate.replace("k", "")
            )
        elif fmt in {AudioFormat.m4a, AudioFormat.aac}:
            postprocessor["preferredquality"] = (
                "256" if bitrate == "auto" else bitrate.replace("k", "")
            )

        def _progress_hook(_status: dict[str, Any]) -> None:
            self._wait_if_paused(job_id)

        ydl_opts: dict[str, Any] = {
            "format": format_selector,
            "outtmpl": out_tmpl,
            "ffmpeg_location": ffmpeg_path,
            "quiet": True,
            "no_warnings": True,
            "concurrent_fragment_downloads": 4,
            "retries": 5,
            "fragment_retries": 5,
            "socket_timeout": 20,
            "progress_hooks": [_progress_hook],
            "postprocessors": [postprocessor],
            **js_opts,
        }
        if fmt == AudioFormat.flac:
            ydl_opts["postprocessor_args"] = {"extractaudio": ["-compression_level", "5"]}

        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([target_url])
        self._wait_if_paused(job_id)
        on_converting()

        expected = dest_dir / f"{stem}.{fmt.value}"
        if expected.exists():
            return expected
        matches = list(dest_dir.glob(f"{stem}.*"))
        if matches:
            return matches[0]
        raise RuntimeError(f"yt-dlp did not produce an audio file for '{meta.title}'.")


def _temp_cache_dirs() -> list[Path]:
    """Return managed temporary cache directories safe to clear without touching user data."""
    app_cache = get_app_paths().cache_dir
    dirs: list[Path] = [app_cache / "bundles", app_cache / "tmp"]
    try:
        from spotdl.utils.config import get_temp_path

        spotdl_tmp = Path(get_temp_path())
        if spotdl_tmp not in dirs:
            dirs.append(spotdl_tmp)
    except Exception:  # noqa: BLE001
        pass
    return dirs


def get_cache_status() -> CacheMaintenanceResponse:
    """Measure temporary download cache size and file count (never scans music library)."""
    dirs = _temp_cache_dirs()
    total_bytes = 0
    total_files = 0
    locations: list[str] = []
    for folder in dirs:
        locations.append(str(folder))
        if not folder.exists():
            continue
        for item in folder.rglob("*"):
            if item.is_file():
                try:
                    total_bytes += item.stat().st_size
                    total_files += 1
                except OSError:
                    pass
    return CacheMaintenanceResponse(
        cache_bytes=total_bytes,
        cache_files=total_files,
        locations=locations,
    )


def clean_temporary_cache() -> CacheMaintenanceResponse:
    """Remove temporary bundles and transcode scratch files while keeping music, config, and Deno."""
    dirs = _temp_cache_dirs()
    freed_bytes = 0
    removed_files = 0
    locations: list[str] = []
    for folder in dirs:
        locations.append(str(folder))
        if not folder.exists():
            continue
        for item in sorted(folder.rglob("*"), reverse=True):
            if item.is_file():
                try:
                    freed_bytes += item.stat().st_size
                    item.unlink()
                    removed_files += 1
                except OSError:
                    pass
            elif item.is_dir():
                try:
                    item.rmdir()
                except OSError:
                    pass
    remaining = get_cache_status()
    return CacheMaintenanceResponse(
        cache_bytes=remaining.cache_bytes,
        cache_files=remaining.cache_files,
        freed_bytes=freed_bytes,
        removed_files=removed_files,
        locations=locations,
    )
