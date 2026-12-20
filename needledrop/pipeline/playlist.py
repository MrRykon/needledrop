"""Cross-platform playlist import, export, and ISRC/fuzzy matching converter."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Literal, Optional

from pydantic import BaseModel, Field
from rapidfuzz import fuzz

from needledrop.models import TrackMetadata
from needledrop.pipeline.dedup import track_fingerprint

_EXTINF_RE = re.compile(r"^#EXTINF:(-?\d+)\s*,\s*(.+)$")


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]+", " ", (text or "").lower())).strip()


class MatchedTrack(BaseModel):
    """Result of matching one source playlist track against a target catalog."""

    source: TrackMetadata
    matched: TrackMetadata
    method: Literal["isrc", "fuzzy"]
    score: float


class PlaylistConversionReport(BaseModel):
    """Summary of converting a playlist between streaming platforms."""

    total_source: int = 0
    matched: list[MatchedTrack] = Field(default_factory=list)
    unmatched: list[TrackMetadata] = Field(default_factory=list)
    duplicates_skipped: int = 0


def parse_playlist_file(path: Path) -> list[TrackMetadata]:
    """Parse a playlist from ``.m3u``/``.m3u8``, ``.json``, or plain ``.txt`` file."""
    if not path.exists():
        raise FileNotFoundError(f"Playlist file not found: {path}")

    raw = path.read_text(encoding="utf-8")
    ext = path.suffix.lower()

    if ext == ".json":
        data = json.loads(raw)
        items = data.get("tracks", data) if isinstance(data, dict) else data
        return [TrackMetadata.model_validate(item) for item in items]

    tracks: list[TrackMetadata] = []
    if ext in {".m3u", ".m3u8"}:
        pending_title = ""
        pending_artists: list[str] = []
        pending_dur: Optional[int] = None
        for line in raw.splitlines():
            stripped = line.strip()
            if not stripped or stripped == "#EXTM3U":
                continue
            m = _EXTINF_RE.match(stripped)
            if m:
                dur = int(m.group(1))
                pending_dur = dur if dur >= 0 else None
                label = m.group(2).strip()
                if " - " in label:
                    artist_part, title_part = label.split(" - ", 1)
                    pending_artists = [a.strip() for a in artist_part.split(",") if a.strip()]
                    pending_title = title_part.strip()
                else:
                    pending_artists = []
                    pending_title = label
                continue
            if stripped.startswith("#"):
                continue
            title = pending_title or Path(stripped).stem
            tracks.append(
                TrackMetadata(
                    id=f"m3u-{len(tracks) + 1}",
                    title=title,
                    artists=pending_artists,
                    duration_sec=pending_dur,
                    source_url=stripped,
                )
            )
            pending_title = ""
            pending_artists = []
            pending_dur = None
        return tracks

    # Plain text: one "Artist - Title" or URL per line
    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if " - " in stripped and not stripped.startswith(("http://", "https://")):
            artist_part, title_part = stripped.split(" - ", 1)
            tracks.append(
                TrackMetadata(
                    id=f"txt-{len(tracks) + 1}",
                    title=title_part.strip(),
                    artists=[a.strip() for a in artist_part.split(",") if a.strip()],
                )
            )
        else:
            tracks.append(
                TrackMetadata(
                    id=f"txt-{len(tracks) + 1}",
                    title=stripped,
                    source_url=stripped if stripped.startswith(("http://", "https://")) else "",
                )
            )
    return tracks


def export_playlist(
    tracks: list[TrackMetadata],
    output_path: Path,
    fmt: Literal["m3u", "json", "txt"] = "m3u",
) -> Path:
    """Export normalized tracks to ``.m3u``, ``.json``, or ``.txt`` format."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if fmt == "json":
        payload = {"tracks": [t.model_dump(mode="json") for t in tracks]}
        output_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return output_path

    if fmt == "txt":
        lines = [
            f"{', '.join(t.artists)} - {t.title}" if t.artists else t.title
            for t in tracks
        ]
        output_path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
        return output_path

    lines = ["#EXTM3U"]
    for t in tracks:
        dur = t.duration_sec if isinstance(t.duration_sec, int) and t.duration_sec >= 0 else -1
        artist_prefix = f"{', '.join(t.artists)} - " if t.artists else ""
        lines.append(f"#EXTINF:{dur},{artist_prefix}{t.title}")
        lines.append(t.source_url or f"{artist_prefix}{t.title}")
    output_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return output_path


class PlaylistConverter:
    """Match tracks from a source playlist against a target platform catalog."""

    def match_tracks(
        self,
        source_tracks: list[TrackMetadata],
        target_catalog: list[TrackMetadata],
        *,
        threshold: float = 82.0,
    ) -> PlaylistConversionReport:
        by_isrc: dict[str, TrackMetadata] = {}
        catalog_index: list[tuple[str, TrackMetadata]] = []
        for candidate in target_catalog:
            if candidate.isrc and candidate.isrc.strip():
                by_isrc[candidate.isrc.strip().upper()] = candidate
            key = _norm(f"{' '.join(candidate.artists)} {candidate.title}")
            catalog_index.append((key, candidate))

        seen_fps: set[str] = set()
        matched: list[MatchedTrack] = []
        unmatched: list[TrackMetadata] = []
        duplicates_skipped = 0

        for src in source_tracks:
            fp = track_fingerprint(src)
            if fp in seen_fps:
                duplicates_skipped += 1
                continue
            seen_fps.add(fp)

            if src.isrc and src.isrc.strip().upper() in by_isrc:
                matched.append(
                    MatchedTrack(
                        source=src,
                        matched=by_isrc[src.isrc.strip().upper()],
                        method="isrc",
                        score=100.0,
                    )
                )
                continue

            src_key = _norm(f"{' '.join(src.artists)} {src.title}")
            best_score = 0.0
            best_candidate: Optional[TrackMetadata] = None
            for cand_key, cand in catalog_index:
                score = float(fuzz.token_sort_ratio(src_key, cand_key))
                if score > best_score:
                    best_score = score
                    best_candidate = cand

            if best_candidate is not None and best_score >= threshold:
                matched.append(
                    MatchedTrack(
                        source=src,
                        matched=best_candidate,
                        method="fuzzy",
                        score=round(best_score, 2),
                    )
                )
            else:
                unmatched.append(src)

        return PlaylistConversionReport(
            total_source=len(source_tracks),
            matched=matched,
            unmatched=unmatched,
            duplicates_skipped=duplicates_skipped,
        )
