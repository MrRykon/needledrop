"""Apple Music provider adapter.

Supports two explicit modes:
- ``metadata_fallback`` (default): resolves public Apple Music links via Apple's public
  iTunes Lookup API (no login required) and downloads audio via fallback search matching.
- ``external_cli``: delegates authenticated/subscription downloads (ALAC/AAC/Atmos)
  to a user-installed CLI such as ``gamdl`` (https://github.com/glomatico/gamdl) or
  ``apple-music-downloader`` (https://github.com/zhaarey/apple-music-downloader).
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import parse_qs, urlparse

import requests

from needledrop.config.store import SecretsStore
from needledrop.models import (
    AudioFormat,
    InspectResponse,
    ProviderCapabilities,
    ProviderMode,
    SourceType,
    TrackMetadata,
)
from needledrop.providers.base import (
    ProviderAdapter,
    ProviderAuthError,
    ProviderDependencyError,
    ProviderError,
    ProviderRateLimitError,
)

_APPLE_PATH_RE = re.compile(
    r"^/(?:(?P<storefront>[a-z]{2})/)?(?P<kind>album|song|playlist)(?:/[^/]+)?/(?P<id>(?:pl\.)?[A-Za-z0-9._-]+)"
)

HttpGetFn = Callable[..., Any]
FallbackDownloaderFn = Callable[[TrackMetadata, Path, str, AudioFormat, str, Optional[str]], Path]


def parse_apple_music_url(url: str) -> Optional[dict[str, str]]:
    """Extract storefront, content kind, and catalog ID from an Apple Music URL."""
    cleaned = url.strip()
    if not cleaned:
        return None
    candidate = cleaned if "://" in cleaned else f"https://{cleaned}"
    parsed = urlparse(candidate)
    host = (parsed.hostname or "").lower()
    if host not in {"music.apple.com", "itunes.apple.com"}:
        return None
    match = _APPLE_PATH_RE.match(parsed.path or "")
    if not match:
        return None
    qs = parse_qs(parsed.query)
    track_id = qs.get("i", [None])[0]
    kind = match.group("kind")
    if kind == "album" and track_id:
        return {
            "storefront": (match.group("storefront") or "us").lower(),
            "kind": "song",
            "id": track_id,
        }
    return {
        "storefront": (match.group("storefront") or "us").lower(),
        "kind": kind,
        "id": match.group("id"),
    }


def _upgrade_artwork(url: Optional[str]) -> Optional[str]:
    if not url:
        return None
    return re.sub(r"/\d+x\d+bb\.(jpg|png|webp)$", r"/1000x1000bb.\1", url)


def _extract_year(raw: Optional[str]) -> Optional[int]:
    if not raw:
        return None
    m = re.match(r"^(\d{4})", str(raw))
    if m:
        yr = int(m.group(1))
        if 1900 <= yr <= 2100:
            return yr
    return None


def _default_fallback_download(
    track: TrackMetadata,
    dest_dir: Path,
    stem: str,
    fmt: AudioFormat,
    bitrate: str,
    ffmpeg_path: Optional[str],
) -> Path:
    from needledrop.downloader import DownloadManager

    mgr = DownloadManager(base_dir=dest_dir)
    if not ffmpeg_path:
        from needledrop.downloader import resolve_ffmpeg_path

        ffmpeg_path, _ = resolve_ffmpeg_path()
    if not ffmpeg_path:
        raise ProviderDependencyError("FFmpeg is required for fallback audio matching.")
    search_meta = track.model_copy(update={"source": SourceType.search, "source_url": ""})
    return mgr._download_single_track(  # noqa: SLF001
        meta=search_meta,
        dest_dir=dest_dir,
        stem=stem,
        fmt=fmt,
        bitrate=bitrate,
        ffmpeg_path=ffmpeg_path,
        on_converting=lambda: None,
    )


class AppleMusicAdapter(ProviderAdapter):
    """Adapter for Apple Music tracks, albums, and playlists."""

    name = "apple_music"

    def __init__(
        self,
        secrets: Optional[SecretsStore] = None,
        storefront: str = "us",
        http_get: Optional[HttpGetFn] = None,
        fallback_downloader: Optional[FallbackDownloaderFn] = None,
        which_fn: Callable[[str], Optional[str]] = shutil.which,
        runner: Callable[..., Any] = subprocess.run,
    ) -> None:
        self.secrets = secrets or SecretsStore()
        self.storefront = storefront
        self._http_get = http_get or requests.get
        self._fallback_downloader = fallback_downloader or _default_fallback_download
        self._which = which_fn
        self._runner = runner

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            name=self.name,
            display_name="Apple Music",
            supported_modes=[ProviderMode.metadata_fallback, ProviderMode.external_cli],
            default_mode=ProviderMode.metadata_fallback,
            requires_auth_for_direct=True,
            works_with_public_links=True,
            supported_formats=[
                AudioFormat.alac,
                AudioFormat.aac,
                AudioFormat.m4a,
                AudioFormat.flac,
                AudioFormat.mp3,
                AudioFormat.wav,
            ],
            external_tools=["gamdl", "apple-music-downloader"],
            notes=(
                "Public songs/albums resolve metadata via Apple's iTunes Lookup API + fallback match. "
                "external_cli delegates authenticated ALAC/AAC downloads to user-installed gamdl "
                "with cookies (NEEDLEDROP_APPLE_MUSIC_COOKIES_PATH)."
            ),
        )

    def can_handle(self, target: str) -> bool:
        return parse_apple_music_url(target) is not None

    def classify(self, target: str) -> SourceType:
        info = parse_apple_music_url(target)
        if not info:
            raise ProviderError(f"Not an Apple Music URL: {target}")
        if info["kind"] == "album":
            return SourceType.apple_music_album
        if info["kind"] == "playlist":
            return SourceType.apple_music_playlist
        return SourceType.apple_music_track

    def _find_cli(self) -> Optional[str]:
        for binary in ("gamdl", "apple-music-downloader"):
            found = self._which(binary)
            if found:
                return found
        return None

    def validate_mode(self, mode: ProviderMode) -> list[str]:
        issues = super().validate_mode(mode)
        if issues:
            return issues
        if mode == ProviderMode.external_cli:
            if not self._find_cli():
                issues.append(
                    "Neither 'gamdl' nor 'apple-music-downloader' was found in PATH. "
                    "Install gamdl (https://github.com/glomatico/gamdl) to use external_cli mode."
                )
            if not self.secrets.get("apple_music", "cookies_path"):
                issues.append(
                    "Apple Music cookies file not configured. Set NEEDLEDROP_APPLE_MUSIC_COOKIES_PATH "
                    "or store 'cookies_path' under 'apple_music' in credentials.json."
                )
        return issues

    def inspect(
        self,
        target: str,
        *,
        mode: Optional[ProviderMode] = None,
    ) -> InspectResponse:
        effective_mode = self.resolve_mode(mode)
        info = parse_apple_music_url(target)
        if not info:
            raise ProviderError(f"Invalid Apple Music URL: {target}")
        source = self.classify(target)

        if effective_mode == ProviderMode.external_cli:
            issues = self.validate_mode(effective_mode)
            if issues:
                if "cookies" in issues[0].lower():
                    raise ProviderAuthError(issues[0])
                raise ProviderDependencyError(issues[0])

        # Playlist IDs (pl.*) aren't exposed by the unauthenticated iTunes Lookup API.
        if info["kind"] == "playlist" and effective_mode == ProviderMode.metadata_fallback:
            raise ProviderAuthError(
                "Apple Music playlists require authenticated access. Configure gamdl + cookies "
                "and run with --mode external_cli."
            )

        lookup_url = "https://itunes.apple.com/lookup"
        resp = self._http_get(
            lookup_url,
            params={
                "id": info["id"],
                "country": info["storefront"] or self.storefront,
                "entity": "song",
            },
            timeout=15,
        )
        status_code = getattr(resp, "status_code", 200)
        if status_code == 429:
            raise ProviderRateLimitError("iTunes Lookup API rate limit exceeded.")
        if hasattr(resp, "raise_for_status"):
            resp.raise_for_status()
        payload = resp.json()
        results = payload.get("results", [])

        collection_title: Optional[str] = None
        tracks: list[TrackMetadata] = []
        for item in results:
            wrapper = item.get("wrapperType")
            if wrapper == "collection" and not collection_title:
                collection_title = item.get("collectionName")
            if wrapper != "track" and item.get("kind") != "song":
                continue
            dur_ms = item.get("trackTimeMillis")
            tracks.append(
                TrackMetadata(
                    id=str(item.get("trackId") or info["id"]),
                    title=str(item.get("trackName") or "Untitled"),
                    artists=[str(item.get("artistName") or "Unknown Artist")],
                    album=str(item.get("collectionName") or collection_title or ""),
                    year=_extract_year(item.get("releaseDate")),
                    track_number=item.get("trackNumber"),
                    genre=str(item.get("primaryGenreName") or ""),
                    duration_sec=int(dur_ms // 1000) if isinstance(dur_ms, (int, float)) else None,
                    cover_url=_upgrade_artwork(item.get("artworkUrl100")),
                    source=source,
                    source_url=str(item.get("trackViewUrl") or target),
                    isrc=item.get("isrc") or None,
                    lyrics_available=False,
                )
            )

        if not tracks:
            raise ProviderError(f"No Apple Music tracks found for catalog ID '{info['id']}'.")

        return InspectResponse(
            source=source,
            collection_title=collection_title or tracks[0].album or tracks[0].title,
            tracks=tracks,
        )

    def download_track(
        self,
        track: TrackMetadata,
        dest_dir: Path,
        stem: str,
        fmt: AudioFormat,
        *,
        mode: Optional[ProviderMode] = None,
        bitrate: str = "auto",
        ffmpeg_path: Optional[str] = None,
    ) -> Path:
        effective_mode = self.resolve_mode(mode)
        dest_dir.mkdir(parents=True, exist_ok=True)

        if effective_mode == ProviderMode.external_cli:
            cli_path = self._find_cli()
            if not cli_path:
                raise ProviderDependencyError(
                    "Neither 'gamdl' nor 'apple-music-downloader' is installed in PATH."
                )
            cookies_path = self.secrets.get("apple_music", "cookies_path")
            if not cookies_path:
                raise ProviderAuthError(
                    "Apple Music cookies file required (NEEDLEDROP_APPLE_MUSIC_COOKIES_PATH)."
                )
            if not track.source_url or track.source_url.strip().startswith("-"):
                raise ProviderError("Refusing unsafe target starting with '-'.")
            cmd = [
                cli_path,
                "--cookies-path",
                cookies_path,
                "--output-path",
                str(dest_dir),
                track.source_url,
            ]
            self._runner(cmd, check=True, capture_output=True, timeout=300)
            matches = sorted(dest_dir.glob("*"), key=lambda p: p.stat().st_mtime, reverse=True)
            audio_matches = [p for p in matches if p.is_file() and p.suffix.lower() in {".m4a", ".flac", ".mp3", ".alac", ".aac", ".opus", ".wav"}]
            if audio_matches:
                return audio_matches[0]
            raise ProviderError(f"External CLI '{Path(cli_path).name}' did not produce an audio file.")

        return self._fallback_downloader(track, dest_dir, stem, fmt, bitrate, ffmpeg_path)
