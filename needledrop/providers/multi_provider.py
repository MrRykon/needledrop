"""Multi-platform aggregator adapter.

Covers YouTube / YouTube Music, Qobuz, Tidal, Deezer, SoundCloud, Bandcamp, and plain
search queries. Supports:
- ``metadata_fallback`` (default): uses ``yt-dlp`` directly for YouTube/SoundCloud/Bandcamp/search.
- ``external_cli``: delegates Qobuz/Tidal/Deezer/multi-source URLs to user-installed
  ``streamrip`` (``rip``, https://github.com/nathom/streamrip) or ``mdl``
  (https://github.com/labithiotis/mdl).
"""

from __future__ import annotations

import shutil
import subprocess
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
from needledrop.providers.base import (
    ProviderAdapter,
    ProviderAuthError,
    ProviderDependencyError,
    ProviderError,
)

InspectorFn = Callable[[str], InspectResponse]
DownloaderFn = Callable[[TrackMetadata, Path, str, AudioFormat, str, Optional[str]], Path]

_HOST_SOURCE_MAP: dict[str, SourceType] = {
    "open.qobuz.com": SourceType.qobuz,
    "play.qobuz.com": SourceType.qobuz,
    "tidal.com": SourceType.tidal,
    "listen.tidal.com": SourceType.tidal,
    "deezer.com": SourceType.deezer,
    "www.deezer.com": SourceType.deezer,
    "link.deezer.com": SourceType.deezer,
    "soundcloud.com": SourceType.soundcloud,
    "on.soundcloud.com": SourceType.soundcloud,
    "m.soundcloud.com": SourceType.soundcloud,
}

_AUTH_REQUIRED_SOURCES = frozenset({SourceType.qobuz, SourceType.tidal, SourceType.deezer})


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
    from needledrop.downloader import DownloadManager, resolve_ffmpeg_path

    if not ffmpeg_path:
        ffmpeg_path, _ = resolve_ffmpeg_path()
    if not ffmpeg_path:
        raise ProviderDependencyError("FFmpeg is required for multi-provider audio extraction.")
    mgr = DownloadManager(base_dir=dest_dir)
    return mgr._download_single_track(  # noqa: SLF001
        meta=track,
        dest_dir=dest_dir,
        stem=stem,
        fmt=fmt,
        bitrate=bitrate,
        ffmpeg_path=ffmpeg_path,
        on_converting=lambda: None,
    )


class MultiProviderAdapter(ProviderAdapter):
    """Fallback & aggregator adapter covering YouTube, SoundCloud, Bandcamp, Qobuz, Tidal, and Deezer."""

    name = "multi_provider"

    def __init__(
        self,
        secrets: Optional[SecretsStore] = None,
        inspector_fn: Optional[InspectorFn] = None,
        downloader_fn: Optional[DownloaderFn] = None,
        which_fn: Callable[[str], Optional[str]] = shutil.which,
        runner: Callable[..., Any] = subprocess.run,
    ) -> None:
        self.secrets = secrets or SecretsStore()
        self._inspector_fn = inspector_fn or _default_inspector
        self._downloader_fn = downloader_fn or _default_downloader
        self._which = which_fn
        self._runner = runner

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            name=self.name,
            display_name="Multi-Provider (YouTube / Qobuz / Tidal / Deezer / SoundCloud / Bandcamp)",
            supported_modes=[ProviderMode.metadata_fallback, ProviderMode.external_cli],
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
            external_tools=["rip", "mdl"],
            notes=(
                "YouTube, SoundCloud, Bandcamp, and search queries work publicly via yt-dlp. "
                "Qobuz, Tidal, and Deezer direct lossless downloads require an active subscription "
                "and delegate to user-installed streamrip ('rip') or 'mdl'."
            ),
        )

    def can_handle(self, target: str) -> bool:
        return bool(target.strip())

    def classify(self, target: str) -> SourceType:
        cleaned = target.strip()
        if not cleaned:
            return SourceType.search
        candidate = cleaned if "://" in cleaned else f"https://{cleaned}"
        parsed = urlparse(candidate)
        host = (parsed.hostname or "").lower()
        path = parsed.path or ""

        if host in _HOST_SOURCE_MAP:
            return _HOST_SOURCE_MAP[host]
        if host.endswith(".bandcamp.com") or host == "bandcamp.com":
            return SourceType.bandcamp
        if host in {
            "youtube.com",
            "www.youtube.com",
            "m.youtube.com",
            "music.youtube.com",
            "youtu.be",
            "www.youtu.be",
        }:
            if path.startswith("/playlist") or (
                "list=" in parsed.query and not path.startswith("/watch") and not host.endswith("youtu.be")
            ):
                return SourceType.youtube_playlist
            if (
                (host.endswith("youtu.be") and path.strip("/"))
                or path.startswith("/watch")
                or path.startswith("/shorts/")
            ):
                return SourceType.youtube_video
        return SourceType.search

    def _find_cli(self) -> Optional[str]:
        for binary in ("rip", "mdl"):
            found = self._which(binary)
            if found:
                return found
        return None

    def validate_mode(self, mode: ProviderMode) -> list[str]:
        issues = super().validate_mode(mode)
        if issues:
            return issues
        if mode == ProviderMode.external_cli and not self._find_cli():
            issues.append(
                "Neither 'rip' (streamrip) nor 'mdl' was found in PATH. "
                "Install streamrip (https://github.com/nathom/streamrip) or mdl "
                "(https://github.com/labithiotis/mdl)."
            )
        return issues

    def inspect(
        self,
        target: str,
        *,
        mode: Optional[ProviderMode] = None,
    ) -> InspectResponse:
        effective_mode = self.resolve_mode(mode)
        source = self.classify(target)
        if source in _AUTH_REQUIRED_SOURCES and effective_mode == ProviderMode.external_cli:
            cli_path = self._find_cli()
            if not cli_path:
                raise ProviderDependencyError(
                    f"Direct {source.value} access requires 'rip' (streamrip) or 'mdl' in PATH."
                )
            token = self.secrets.get(source.value, "token") or self.secrets.get(
                "multi_provider", f"{source.value}_token"
            )
            if not token:
                raise ProviderAuthError(
                    f"Missing session token for {source.value}. Set "
                    f"NEEDLEDROP_{source.value.upper()}_TOKEN."
                )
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
        dest_dir.mkdir(parents=True, exist_ok=True)

        if effective_mode == ProviderMode.external_cli:
            cli_path = self._find_cli()
            if not cli_path:
                raise ProviderDependencyError(
                    "Neither 'rip' (streamrip) nor 'mdl' is installed in PATH."
                )
            if track.source in _AUTH_REQUIRED_SOURCES:
                token = self.secrets.get(track.source.value, "token") or self.secrets.get(
                    "multi_provider", f"{track.source.value}_token"
                )
                if not token:
                    raise ProviderAuthError(
                        f"Missing session token for {track.source.value}. Set "
                        f"NEEDLEDROP_{track.source.value.upper()}_TOKEN."
                    )
            if not track.source_url or track.source_url.strip().startswith("-"):
                raise ProviderError("Refusing unsafe target starting with '-'.")
            is_rip = Path(cli_path).name.startswith("rip")
            cmd = (
                [cli_path, "url", track.source_url]
                if is_rip
                else [cli_path, track.source_url, "--output", str(dest_dir)]
            )
            self._runner(cmd, check=True, capture_output=True, timeout=300)
            matches = sorted(dest_dir.glob("*"), key=lambda p: p.stat().st_mtime, reverse=True)
            audio_matches = [
                p
                for p in matches
                if p.is_file()
                and p.suffix.lower() in {".flac", ".alac", ".m4a", ".mp3", ".opus", ".aac", ".wav"}
            ]
            if audio_matches:
                return audio_matches[0]
            raise ProviderError(
                f"External CLI '{Path(cli_path).name}' did not produce an audio file."
            )

        return self._downloader_fn(track, dest_dir, stem, fmt, bitrate, ffmpeg_path)
