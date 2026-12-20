"""Spotify provider adapter (public metadata + YouTube matching via spotDL)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import urlparse

from needledrop.config.store import SecretsStore
from needledrop.models import (
    AudioFormat,
    InspectResponse,
    ProviderCapabilities,
    ProviderMode,
    SourceType,
    TrackMetadata,
)
from needledrop.providers.base import ProviderAdapter, ProviderAuthError, ProviderError

_SPOTIFY_URI_RE = re.compile(r"^spotify:(track|album|playlist|artist):([A-Za-z0-9]+)$")
_SPOTIFY_PATH_RE = re.compile(r"^/(?:intl-[a-z]{2}/)?(track|album|playlist|artist)/([A-Za-z0-9]+)")

InspectorFn = Callable[[str], InspectResponse]
DownloaderFn = Callable[[TrackMetadata, Path, str, AudioFormat, str, Optional[str]], Path]


def _default_inspector(target: str) -> InspectResponse:
    from needledrop.downloader import inspect_url

    return inspect_url(target)


def _default_downloader(
    track: TrackMetadata,
    dest_dir: Path,
    stem: str,
    fmt: AudioFormat,
    bitrate: str,
    ffmpeg_path: Optional[str],
) -> Path:
    from spotdl.download.downloader import Downloader
    from spotdl.types.song import Song

    from needledrop.downloader import ensure_spotify_client

    if not track.source_url:
        raise ProviderError(f"Missing Spotify source_url for '{track.title}'.")
    ensure_spotify_client()
    song = Song.from_url(track.source_url)
    opts: dict[str, Any] = {
        "format": fmt.value,
        "output": str(dest_dir / f"{stem}.{{output-ext}}"),
        "simple_tui": True,
        "lyrics_providers": [],
        "audio_providers": ["youtube-music", "youtube"],
        "overwrite": "force",
    }
    if ffmpeg_path:
        opts["ffmpeg"] = ffmpeg_path
    if bitrate and bitrate != "auto":
        opts["bitrate"] = bitrate
    downloader = Downloader(opts)  # type: ignore[arg-type]
    try:
        _, path = downloader.download_song(song)
    finally:
        loop = getattr(downloader, "loop", None)
        if loop is not None and not loop.is_running() and not loop.is_closed():
            loop.close()
    if path is None or not Path(path).exists():
        raise ProviderError(f"spotDL could not download '{track.title}'.")
    return Path(path)


class SpotifyAdapter(ProviderAdapter):
    """Adapter for Spotify links and URIs backed by spotDL."""

    name = "spotify"

    def __init__(
        self,
        secrets: Optional[SecretsStore] = None,
        inspector_fn: Optional[InspectorFn] = None,
        downloader_fn: Optional[DownloaderFn] = None,
    ) -> None:
        self.secrets = secrets or SecretsStore()
        self._inspector_fn = inspector_fn or _default_inspector
        self._downloader_fn = downloader_fn or _default_downloader

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            name=self.name,
            display_name="Spotify",
            supported_modes=[ProviderMode.metadata_fallback, ProviderMode.authenticated_direct],
            default_mode=ProviderMode.metadata_fallback,
            requires_auth_for_direct=True,
            works_with_public_links=True,
            supported_formats=[
                AudioFormat.flac,
                AudioFormat.alac,
                AudioFormat.wav,
                AudioFormat.opus,
                AudioFormat.aac,
                AudioFormat.m4a,
                AudioFormat.mp3,
            ],
            external_tools=[],
            notes=(
                "Public links work via spotDL metadata + YouTube matching (no login). "
                "authenticated_direct checks NEEDLEDROP_SPOTIFY_CLIENT_ID / CLIENT_SECRET."
            ),
        )

    def can_handle(self, target: str) -> bool:
        return self._match_source(target) is not None

    def _match_source(self, target: str) -> Optional[SourceType]:
        cleaned = target.strip()
        if not cleaned:
            return None
        uri_match = _SPOTIFY_URI_RE.match(cleaned)
        if uri_match:
            return SourceType(f"spotify_{uri_match.group(1)}")
        candidate = cleaned if "://" in cleaned else f"https://{cleaned}"
        parsed = urlparse(candidate)
        host = (parsed.hostname or "").lower()
        if host in {"open.spotify.com", "play.spotify.com"}:
            path_match = _SPOTIFY_PATH_RE.match(parsed.path or "")
            if path_match:
                return SourceType(f"spotify_{path_match.group(1)}")
        return None

    def classify(self, target: str) -> SourceType:
        matched = self._match_source(target)
        if matched is None:
            raise ProviderError(f"Not a Spotify URL or URI: {target}")
        return matched

    def validate_mode(self, mode: ProviderMode) -> list[str]:
        issues = super().validate_mode(mode)
        if issues:
            return issues
        if mode == ProviderMode.authenticated_direct:
            if not self.secrets.get("spotify", "client_id") or not self.secrets.get(
                "spotify", "client_secret"
            ):
                issues.append(
                    "Missing Spotify API credentials (NEEDLEDROP_SPOTIFY_CLIENT_ID and "
                    "NEEDLEDROP_SPOTIFY_CLIENT_SECRET)."
                )
        return issues

    def inspect(
        self,
        target: str,
        *,
        mode: Optional[ProviderMode] = None,
    ) -> InspectResponse:
        effective_mode = self.resolve_mode(mode)
        if effective_mode == ProviderMode.authenticated_direct:
            issues = self.validate_mode(effective_mode)
            if issues:
                raise ProviderAuthError(issues[0])
        return self._inspector_fn(target)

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
        if effective_mode == ProviderMode.authenticated_direct:
            issues = self.validate_mode(effective_mode)
            if issues:
                raise ProviderAuthError(issues[0])
        dest_dir.mkdir(parents=True, exist_ok=True)
        return self._downloader_fn(track, dest_dir, stem, fmt, bitrate, ffmpeg_path)
