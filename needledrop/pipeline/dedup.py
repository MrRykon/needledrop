"""SQLite-backed deduplication index keyed by deterministic SHA-256 track fingerprint."""

from __future__ import annotations

import hashlib
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from needledrop.models import AudioFormat, TrackMetadata

_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")


def _normalize_text(value: str) -> str:
    return _NON_ALNUM_RE.sub(" ", (value or "").lower()).strip()


def track_fingerprint(meta: TrackMetadata) -> str:
    """Compute a deterministic SHA-256 fingerprint for deduplication.

    Uses ``isrc:<ISRC>`` when available for cross-platform accuracy, otherwise falls
    back to normalized ``meta:<primary_artist>|<title>|<album>``.
    """
    if meta.isrc and meta.isrc.strip():
        seed = f"isrc:{meta.isrc.strip().upper()}"
    else:
        primary_artist = _normalize_text(meta.artists[0] if meta.artists else "")
        title = _normalize_text(meta.title)
        album = _normalize_text(meta.album)
        seed = f"meta:{primary_artist}|{title}|{album}"
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()


class DeduplicationIndex:
    """Persistent SQLite index tracking downloaded tracks by fingerprint/ISRC."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(str(self.db_path), timeout=10.0)

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS downloaded_tracks (
                    fingerprint TEXT PRIMARY KEY,
                    external_id TEXT,
                    isrc TEXT,
                    title TEXT,
                    artist TEXT,
                    format TEXT,
                    file_path TEXT,
                    created_at TEXT
                )
                """
            )
            conn.commit()

    def find_existing(
        self,
        meta: TrackMetadata,
        fmt: AudioFormat,
        *,
        verify_on_disk: bool = True,
    ) -> Optional[Path]:
        """Return existing output path for ``meta``/``fmt`` if recorded and present."""
        fp = track_fingerprint(meta)
        with self._connect() as conn:
            row = conn.execute(
                "SELECT file_path, format FROM downloaded_tracks WHERE fingerprint = ?",
                (fp,),
            ).fetchone()
        if not row:
            return None
        file_path_str, recorded_fmt = row
        if recorded_fmt != fmt.value:
            return None
        candidate = Path(file_path_str)
        if verify_on_disk and not candidate.exists():
            return None
        return candidate

    def record(self, meta: TrackMetadata, fmt: AudioFormat, file_path: Path) -> str:
        """Record (or update) a completed download entry and return its fingerprint."""
        fp = track_fingerprint(meta)
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO downloaded_tracks
                    (fingerprint, external_id, isrc, title, artist, format, file_path, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(fingerprint) DO UPDATE SET
                    external_id = excluded.external_id,
                    isrc = excluded.isrc,
                    title = excluded.title,
                    artist = excluded.artist,
                    format = excluded.format,
                    file_path = excluded.file_path,
                    created_at = excluded.created_at
                """,
                (
                    fp,
                    meta.id,
                    meta.isrc.strip().upper() if meta.isrc else None,
                    meta.title,
                    meta.artists[0] if meta.artists else "",
                    fmt.value,
                    str(file_path),
                    now,
                ),
            )
            conn.commit()
        return fp

    def count(self) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) FROM downloaded_tracks").fetchone()
        return int(row[0]) if row else 0
