"""Amazon Music provider adapter.

Supports:
- Public Amazon Music URLs (``music.amazon.<tld>/(albums|tracks|playlists|user-playlists)/<ASIN>``)
- Purchased Amazon MP3 descriptor files (``.amz`` XML) inspired by ``clamz``
  (https://github.com/wlevine/clamz).
- Explicit ``external_cli`` delegation to user-installed ``clamz`` (for ``.amz`` purchases)
  or ``lucidadl`` / ``lucida-flow`` (for streaming catalog URLs).
"""

from __future__ import annotations

import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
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
    ProviderDependencyError,
    ProviderError,
)

_AMAZON_HOST_RE = re.compile(r"^music\.amazon\.[a-z.]+$")
_AMAZON_PATH_RE = re.compile(
    r"^/(albums|tracks|playlists|user-playlists|artists)/([A-Za-z0-9._-]+)"
)

FallbackDownloaderFn = Callable[[TrackMetadata, Path, str, AudioFormat, str, Optional[str]], Path]


def _local_tag(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def parse_amz_xml(xml_content: str, source_path: str = "") -> list[TrackMetadata]:
    """Parse an Amazon ``.amz`` XML purchase descriptor into TrackMetadata records.

    Safe against external entities (uses Python stdlib ``xml.etree.ElementTree`` without
    entity resolution hooks). Supports both namespaced and unprefixed elements.
    """
    if "<!ENTITY" in xml_content.upper() or "<!DOCTYPE" in xml_content.upper():
        raise ProviderError("Refusing to parse .amz file containing DOCTYPE/ENTITY declarations.")

    try:
        root = ET.fromstring(xml_content)
    except ET.ParseError as exc:
        raise ProviderError(f"Invalid .amz XML descriptor: {exc}") from exc

    tracks: list[TrackMetadata] = []
    for elem in root.iter():
        if _local_tag(elem.tag) != "track":
            continue
        title = ""
        creator = ""
        album = ""
        track_num: Optional[int] = None
        duration_sec: Optional[int] = None
        cover_url: Optional[str] = None
        asin: Optional[str] = None
        genre = ""

        for child in elem:
            tname = _local_tag(child.tag)
            text = (child.text or "").strip()
            if tname == "title":
                title = text
            elif tname == "creator":
                creator = text
            elif tname == "album":
                album = text
            elif tname == "trackNum":
                try:
                    n = int(text)
                    if n >= 1:
                        track_num = n
                except ValueError:
                    pass
            elif tname == "duration":
                try:
                    ms = int(text)
                    if ms >= 0:
                        duration_sec = ms // 1000
                except ValueError:
                    pass
            elif tname == "image" and text:
                cover_url = text
            elif tname == "genre" and text:
                genre = text
            elif tname == "meta":
                rel = (child.attrib.get("rel") or "").lower()
                if rel.endswith("/asin") or rel == "asin":
                    asin = text or None

        if not title:
            continue
        track_id = asin or f"amz-{len(tracks) + 1}"
        tracks.append(
            TrackMetadata(
                id=track_id,
                title=title,
                artists=[creator] if creator else [],
                album=album,
                track_number=track_num,
                genre=genre,
                duration_sec=duration_sec,
                cover_url=cover_url,
                source=SourceType.amazon_amz_file,
                source_url=source_path,
                isrc=None,
                lyrics_available=False,
            )
        )
    return tracks


def parse_amazon_music_url(url: str) -> Optional[dict[str, str]]:
    """Extract kind and ASIN/ID from a music.amazon.* URL."""
    cleaned = url.strip()
    if not cleaned:
        return None
    candidate = cleaned if "://" in cleaned else f"https://{cleaned}"
    parsed = urlparse(candidate)
    host = (parsed.hostname or "").lower()
    if not _AMAZON_HOST_RE.match(host):
        return None
    match = _AMAZON_PATH_RE.match(parsed.path or "")
    if not match:
        return None
    return {"host": host, "kind": match.group(1), "id": match.group(2)}


def _default_fallback_download(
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
        raise ProviderDependencyError("FFmpeg is required for fallback audio matching.")
    mgr = DownloadManager(base_dir=dest_dir)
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


class AmazonMusicAdapter(ProviderAdapter):
    """Adapter for Amazon Music URLs and purchased ``.amz`` descriptor files."""

    name = "amazon_music"

    def __init__(
        self,
        secrets: Optional[SecretsStore] = None,
        fallback_downloader: Optional[FallbackDownloaderFn] = None,
        which_fn: Callable[[str], Optional[str]] = shutil.which,
        runner: Callable[..., Any] = subprocess.run,
    ) -> None:
        self.secrets = secrets or SecretsStore()
        self._fallback_downloader = fallback_downloader or _default_fallback_download
        self._which = which_fn
        self._runner = runner

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            name=self.name,
            display_name="Amazon Music",
            supported_modes=[ProviderMode.metadata_fallback, ProviderMode.external_cli],
            default_mode=ProviderMode.metadata_fallback,
            requires_auth_for_direct=True,
            requires_purchase_for_amz=True,
            works_with_public_links=True,
            supported_formats=[
                AudioFormat.mp3,
                AudioFormat.flac,
                AudioFormat.m4a,
                AudioFormat.wav,
                AudioFormat.opus,
            ],
            external_tools=["clamz", "lucidadl", "lucida-flow"],
            notes=(
                "Parses local .amz purchase descriptors (XML) or Amazon ASIN URLs. "
                "external_cli delegates .amz files to clamz (prior MP3 purchases required) "
                "and catalog URLs to lucidadl / lucida-flow."
            ),
        )

    def can_handle(self, target: str) -> bool:
        cleaned = target.strip()
        if not cleaned:
            return False
        if cleaned.lower().endswith(".amz"):
            return True
        return parse_amazon_music_url(cleaned) is not None

    def classify(self, target: str) -> SourceType:
        cleaned = target.strip()
        if cleaned.lower().endswith(".amz"):
            return SourceType.amazon_amz_file
        info = parse_amazon_music_url(cleaned)
        if not info:
            raise ProviderError(f"Not an Amazon Music URL or .amz file: {target}")
        kind = info["kind"]
        if kind == "albums":
            return SourceType.amazon_music_album
        if kind in {"playlists", "user-playlists"}:
            return SourceType.amazon_music_playlist
        return SourceType.amazon_music_track

    def _find_cli_for(self, is_amz: bool) -> Optional[str]:
        candidates = ("clamz",) if is_amz else ("lucidadl", "lucida-flow")
        for binary in candidates:
            found = self._which(binary)
            if found:
                return found
        return None

    def validate_mode(self, mode: ProviderMode) -> list[str]:
        issues = super().validate_mode(mode)
        if issues:
            return issues
        if mode == ProviderMode.external_cli:
            if not (self._which("clamz") or self._which("lucidadl") or self._which("lucida-flow")):
                issues.append(
                    "No Amazon Music external CLI found in PATH. Install 'clamz' (for .amz purchases), "
                    "'lucidadl', or 'lucida-flow'."
                )
        return issues

    def inspect(
        self,
        target: str,
        *,
        mode: Optional[ProviderMode] = None,
    ) -> InspectResponse:
        self.resolve_mode(mode)
        cleaned = target.strip()
        if cleaned.lower().endswith(".amz"):
            path = Path(cleaned)
            if not path.exists():
                raise ProviderError(f".amz file not found: {path}")
            tracks = parse_amz_xml(path.read_text(encoding="utf-8"), source_path=str(path))
            if not tracks:
                raise ProviderError(f"No tracks found in .amz descriptor: {path}")
            return InspectResponse(
                source=SourceType.amazon_amz_file,
                collection_title=tracks[0].album or path.stem,
                tracks=tracks,
            )

        info = parse_amazon_music_url(cleaned)
        if not info:
            raise ProviderError(f"Invalid Amazon Music URL: {target}")
        source = self.classify(cleaned)
        placeholder = TrackMetadata(
            id=info["id"],
            title=f"Amazon Music {info['kind'].rstrip('s').title()} ({info['id']})",
            artists=[],
            source=source,
            source_url=cleaned,
        )
        return InspectResponse(
            source=source,
            collection_title=placeholder.title,
            tracks=[placeholder],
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
        is_amz = track.source == SourceType.amazon_amz_file or track.source_url.lower().endswith(
            ".amz"
        )

        if effective_mode == ProviderMode.external_cli:
            cli_path = self._find_cli_for(is_amz=is_amz)
            if not cli_path:
                needed = "clamz" if is_amz else "lucidadl or lucida-flow"
                raise ProviderDependencyError(
                    f"External CLI required for Amazon Music external_cli mode: install {needed}."
                )
            if not track.source_url or track.source_url.strip().startswith("-"):
                raise ProviderError("Refusing unsafe target starting with '-'.")
            cmd = (
                [cli_path, "-d", str(dest_dir), track.source_url]
                if is_amz
                else [cli_path, track.source_url, "--output", str(dest_dir)]
            )
            self._runner(cmd, check=True, capture_output=True, timeout=300)
            matches = sorted(dest_dir.glob("*"), key=lambda p: p.stat().st_mtime, reverse=True)
            audio_matches = [
                p for p in matches if p.is_file() and p.suffix.lower() in {".mp3", ".flac", ".m4a", ".wav", ".opus"}
            ]
            if audio_matches:
                return audio_matches[0]
            raise ProviderError(
                f"External CLI '{Path(cli_path).name}' did not produce an audio file."
            )

        return self._fallback_downloader(track, dest_dir, stem, fmt, bitrate, ffmpeg_path)
