"""MusicBrainz Picard-compatible metadata enrichment & local Picard launcher.

Implements the public MusicBrainz WS/2 API and Picard Tag Mapping specification
(https://picard-docs.musicbrainz.org/en/latest/appendices/tag_mapping.html) as clean,
MIT-licensed code — no GPL-2.0 source code is copied from ``metabrainz/picard``.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

import requests
from rapidfuzz import fuzz

from needledrop import __version__
from needledrop.models import EnrichMetadataResponse, TrackMetadata
from needledrop.providers.base import ProviderDependencyError, ProviderError

logger = logging.getLogger("needledrop.metadata.picard")

MUSICBRAINZ_WS_RECORDING_URL = "https://musicbrainz.org/ws/2/recording"
COVER_ART_ARCHIVE_URL = "https://coverartarchive.org/release/{release_id}/front-500"
PICARD_USER_AGENT = f"NeedleDrop/{__version__} (https://github.com/MrRykon/needledrop)"

HttpGetFn = Callable[..., Any]


def _escape_lucene(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').strip()


def _extract_year(raw: Optional[str]) -> Optional[int]:
    if not raw:
        return None
    m = re.match(r"^(\d{4})", str(raw).strip())
    if m:
        yr = int(m.group(1))
        if 1900 <= yr <= 2100:
            return yr
    return None


def _norm_text(value: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]+", " ", (value or "").lower())).strip()


def _join_artist_credit(artist_credit: Any) -> tuple[str, list[str], Optional[str]]:
    if not isinstance(artist_credit, list):
        return "", [], None
    display_parts: list[str] = []
    names: list[str] = []
    first_mbid: Optional[str] = None
    for entry in artist_credit:
        if not isinstance(entry, dict):
            continue
        artist = entry.get("artist") if isinstance(entry.get("artist"), dict) else {}
        name = str(entry.get("name") or artist.get("name") or "").strip()
        joinphrase = str(entry.get("joinphrase") or "")
        if name:
            display_parts.append(name + joinphrase)
            names.append(name)
        if not first_mbid and artist.get("id"):
            first_mbid = str(artist["id"])
    return "".join(display_parts).strip(), names, first_mbid


def _parse_int(raw: Any) -> Optional[int]:
    try:
        val = int(str(raw).strip())
        return val if val >= 1 else None
    except (TypeError, ValueError):
        return None


class PicardMetadataEnricher:
    """Enrich TrackMetadata using MusicBrainz WS/2 API and Picard tag conventions."""

    def __init__(
        self,
        *,
        http_get: Optional[HttpGetFn] = None,
        min_interval_sec: float = 1.0,
        time_fn: Callable[[], float] = time.monotonic,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self._http_get = http_get or requests.get
        self._min_interval_sec = max(0.0, min_interval_sec)
        self._time_fn = time_fn
        self._sleep_fn = sleep_fn
        self._last_request_ts: Optional[float] = None

    def _throttle(self) -> None:
        if self._last_request_ts is None or self._min_interval_sec <= 0:
            self._last_request_ts = self._time_fn()
            return
        elapsed = self._time_fn() - self._last_request_ts
        if elapsed < self._min_interval_sec:
            self._sleep_fn(self._min_interval_sec - elapsed)
        self._last_request_ts = self._time_fn()

    def _query_recordings(self, lucene_query: str) -> list[dict[str, Any]]:
        self._throttle()
        resp = self._http_get(
            MUSICBRAINZ_WS_RECORDING_URL,
            params={"query": lucene_query, "fmt": "json", "limit": 5},
            headers={
                "User-Agent": PICARD_USER_AGENT,
                "Accept": "application/json",
            },
            timeout=15,
        )
        if hasattr(resp, "raise_for_status"):
            resp.raise_for_status()
        payload = resp.json()
        recs = payload.get("recordings") if isinstance(payload, dict) else None
        return recs if isinstance(recs, list) else []

    def _apply_recording(
        self,
        track: TrackMetadata,
        recording: dict[str, Any],
        *,
        fetch_cover_art_archive: bool,
    ) -> TrackMetadata:
        rec_id = str(recording.get("id") or "").strip() or None
        rec_title = str(recording.get("title") or "").strip()
        _, rec_artists, first_artist_mbid = _join_artist_credit(recording.get("artist-credit"))

        isrcs = recording.get("isrcs") if isinstance(recording.get("isrcs"), list) else []
        rec_isrc = str(isrcs[0]).strip().upper() if isrcs else None

        tags = recording.get("tags") if isinstance(recording.get("tags"), list) else []
        top_genre = ""
        if tags:
            sorted_tags = sorted(
                (t for t in tags if isinstance(t, dict) and t.get("name")),
                key=lambda t: int(t.get("count") or 0),
                reverse=True,
            )
            if sorted_tags:
                top_genre = str(sorted_tags[0]["name"]).strip().title()

        releases = recording.get("releases") if isinstance(recording.get("releases"), list) else []
        release = releases[0] if releases and isinstance(releases[0], dict) else {}
        release_id = str(release.get("id") or "").strip() or None
        release_title = str(release.get("title") or "").strip()
        release_year = _extract_year(release.get("date"))
        album_artist_str, _, album_artist_mbid = _join_artist_credit(release.get("artist-credit"))
        rg = release.get("release-group") if isinstance(release.get("release-group"), dict) else {}
        rg_id = str(rg.get("id") or "").strip() or None

        label_info = release.get("label-info") if isinstance(release.get("label-info"), list) else []
        label_name = ""
        if label_info and isinstance(label_info[0], dict):
            lbl = label_info[0].get("label")
            if isinstance(lbl, dict) and lbl.get("name"):
                label_name = str(lbl["name"]).strip()

        media_list = release.get("media") if isinstance(release.get("media"), list) else []
        disc_number: Optional[int] = None
        total_discs: Optional[int] = len(media_list) if media_list else None
        track_number: Optional[int] = None
        total_tracks: Optional[int] = None
        if media_list and isinstance(media_list[0], dict):
            media0 = media_list[0]
            disc_number = _parse_int(media0.get("position")) or 1
            total_tracks = _parse_int(media0.get("track-count"))
            m_tracks = media0.get("track") if isinstance(media0.get("track"), list) else []
            if m_tracks and isinstance(m_tracks[0], dict):
                track_number = _parse_int(m_tracks[0].get("number"))

        cover_url = track.cover_url
        if not cover_url and fetch_cover_art_archive and release_id:
            cover_url = COVER_ART_ARCHIVE_URL.format(release_id=release_id)

        dur_ms = recording.get("length")
        duration_sec = track.duration_sec
        if duration_sec is None and isinstance(dur_ms, (int, float)) and dur_ms >= 0:
            duration_sec = int(dur_ms // 1000)

        return track.model_copy(
            update={
                "title": track.title or rec_title,
                "artists": track.artists or rec_artists,
                "album": track.album or release_title,
                "album_artist": track.album_artist or album_artist_str or (rec_artists[0] if rec_artists else ""),
                "year": track.year or release_year,
                "track_number": track.track_number or track_number,
                "total_tracks": track.total_tracks or total_tracks,
                "disc_number": track.disc_number or disc_number,
                "total_discs": track.total_discs or total_discs,
                "genre": track.genre or top_genre,
                "label": track.label or label_name,
                "duration_sec": duration_sec,
                "cover_url": cover_url,
                "isrc": track.isrc or rec_isrc,
                "musicbrainz_recording_id": rec_id or track.musicbrainz_recording_id,
                "musicbrainz_album_id": release_id or track.musicbrainz_album_id,
                "musicbrainz_artist_id": first_artist_mbid or album_artist_mbid or track.musicbrainz_artist_id,
                "musicbrainz_release_group_id": rg_id or track.musicbrainz_release_group_id,
            }
        )

    def enrich(
        self,
        track: TrackMetadata,
        *,
        fetch_cover_art_archive: bool = True,
        threshold: float = 78.0,
    ) -> EnrichMetadataResponse:
        """Look up a track in MusicBrainz and enrich it with Picard-standard tags."""
        try:
            # 1. Exact ISRC lookup first
            if track.isrc and track.isrc.strip():
                clean_isrc = re.sub(r"[^A-Za-z0-9]", "", track.isrc.strip().upper())
                if clean_isrc:
                    recs = self._query_recordings(f"isrc:{clean_isrc}")
                    if recs:
                        enriched = self._apply_recording(
                            track, recs[0], fetch_cover_art_archive=fetch_cover_art_archive
                        )
                        return EnrichMetadataResponse(
                            track=enriched,
                            matched=True,
                            match_method="isrc",
                            score=100.0,
                        )

            # 2. Fallback recording + artist search scored by rapidfuzz
            if not track.title.strip():
                return EnrichMetadataResponse(track=track, matched=False)
            q_parts = [f'recording:"{_escape_lucene(track.title)}"']
            if track.artists:
                q_parts.append(f'artist:"{_escape_lucene(track.artists[0])}"')
            recs = self._query_recordings(" AND ".join(q_parts))
            if not recs:
                return EnrichMetadataResponse(track=track, matched=False)

            target_key = _norm_text(f"{' '.join(track.artists)} {track.title}")
            best_score = 0.0
            best_rec: Optional[dict[str, Any]] = None
            for rec in recs:
                _, cand_artists, _ = _join_artist_credit(rec.get("artist-credit"))
                cand_key = _norm_text(f"{' '.join(cand_artists)} {rec.get('title', '')}")
                score = float(fuzz.token_sort_ratio(target_key, cand_key))
                if score > best_score:
                    best_score = score
                    best_rec = rec

            if best_rec is None or best_score < threshold:
                return EnrichMetadataResponse(track=track, matched=False, score=round(best_score, 2))

            enriched = self._apply_recording(
                track, best_rec, fetch_cover_art_archive=fetch_cover_art_archive
            )
            return EnrichMetadataResponse(
                track=enriched,
                matched=True,
                match_method="search",
                score=round(best_score, 2),
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("MusicBrainz enrichment skipped for '%s': %s", track.title, exc)
            return EnrichMetadataResponse(track=track, matched=False)


def find_picard_binary(which_fn: Callable[[str], Optional[str]] = shutil.which) -> Optional[str]:
    """Locate a local MusicBrainz Picard executable across Linux, macOS, and Windows."""
    on_path = which_fn("picard")
    if on_path:
        return on_path

    candidates = [
        Path("/Applications/MusicBrainz Picard.app/Contents/MacOS/picard"),
        Path(os.environ.get("PROGRAMFILES", r"C:\Program Files"))
        / "MusicBrainz Picard"
        / "picard.exe",
    ]
    for candidate in candidates:
        if candidate.exists():
            return str(candidate)
    return None


def open_in_picard(
    file_paths: Sequence[Path],
    *,
    which_fn: Callable[[str], Optional[str]] = shutil.which,
    popen_fn: Callable[..., Any] = subprocess.Popen,
) -> bool:
    """Open one or more audio files in the user's local MusicBrainz Picard desktop app."""
    if not file_paths:
        raise ProviderError("No audio files provided to open in Picard.")
    clean_args: list[str] = []
    for path in file_paths:
        raw = str(path)
        if raw.startswith("-"):
            raise ProviderError("Refusing unsafe file path starting with '-'.")
        if not path.exists():
            raise FileNotFoundError(f"Audio file not found: {path}")
        clean_args.append(raw)

    picard_bin = find_picard_binary(which_fn=which_fn)
    if not picard_bin:
        raise ProviderDependencyError(
            "MusicBrainz Picard was not found. Install it from https://picard.musicbrainz.org."
        )
    popen_fn([picard_bin, *clean_args])
    return True
