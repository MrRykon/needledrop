"""Manage music library folders, move/duplicate playlists, and auto-organizing rules."""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from needledrop.config.paths import get_app_paths
from needledrop.downloader import (
    _fetch_cover_bytes,
    embed_metadata,
    is_safe_public_http_url,
    read_embedded_cover,
    read_embedded_lyrics,
    read_embedded_tags,
    resolve_ffmpeg_path,
    sanitize_filename,
    update_history_paths,
)
from needledrop.models import (
    AudioFormat,
    AudioTagsResponse,
    ConvertTracksRequest,
    ConvertTracksResponse,
    CreateFolderRequest,
    DuplicateGroup,
    DuplicatesScanResponse,
    DuplicateTrackItem,
    FolderAction,
    FolderLibraryResponse,
    FolderOperationResponse,
    FolderRule,
    LibraryFolderInfo,
    LibraryTrackItem,
    OrganizeLibraryRequest,
    TrackMetadata,
    UpdateFileTagsRequest,
)

logger = logging.getLogger(__name__)

FOLDER_RULES_FILE = get_app_paths().config_dir / "folder_rules.json"
AUDIO_EXTENSIONS = {".flac", ".mp3", ".wav", ".m4a", ".alac", ".aac", ".opus", ".ogg"}

_TAG_SCAN_CACHE_LOCK = threading.Lock()
_TAG_SCAN_CACHE_MAX_ENTRIES = 4096
_TAG_SCAN_CACHE: dict[
    tuple[str, int, int],
    tuple[str, list[str], str, str, Optional[int], str, Optional[float]],
] = {}


def _clean_list(values: list[str]) -> list[str]:
    seen: set[str] = set()
    cleaned: list[str] = []
    for raw in values:
        item = raw.strip()
        key = item.lower()
        if item and key not in seen:
            seen.add(key)
            cleaned.append(item)
    return cleaned


def sanitize_folder_segment(name: str) -> str:
    """Validate and sanitize a single folder name segment."""
    if "\x00" in name:
        raise ValueError("Folder name cannot contain null bytes.")
    stripped = name.strip()
    if stripped in {"", ".", ".."}:
        raise ValueError("Please provide a valid folder name.")
    cleaned = sanitize_filename(stripped, fallback="")
    if cleaned in {"", ".", ".."}:
        raise ValueError("Please provide a valid folder name.")
    return cleaned


def _normalize_rel_path(rel_path: str) -> str:
    if "\x00" in rel_path:
        raise ValueError("Path cannot contain null bytes.")
    raw = rel_path.replace("\\", "/").strip()
    if raw in {"", "."}:
        return ""
    if raw.startswith("/") or (len(raw) >= 2 and raw[1] == ":"):
        raise ValueError("Absolute paths are not allowed inside the library.")
    parts = [p for p in raw.split("/") if p]
    for part in parts:
        if part in {".", ".."}:
            raise ValueError("Path traversal segments are not allowed.")
    return "/".join(parts)


def _safe_resolve_inside(base_dir: Path, rel_path: str) -> Path:
    """Resolve a relative library path safely inside base_dir, preventing traversal/symlink escape."""
    base_resolved = base_dir.resolve()
    normalized = _normalize_rel_path(rel_path)
    candidate = base_resolved if not normalized else (base_resolved / normalized)
    resolved = candidate.resolve(strict=False)
    try:
        resolved.relative_to(base_resolved)
    except ValueError as exc:
        raise ValueError("Target path escapes the configured music library folder.") from exc
    return resolved


def _resolve_rules_file(rules_file: Optional[Path] = None) -> Path:
    return rules_file if rules_file is not None else FOLDER_RULES_FILE


def load_folder_rules(rules_file: Optional[Path] = None) -> list[FolderRule]:
    """Load persisted smart folder rules from disk."""
    path = _resolve_rules_file(rules_file)
    if not path.exists():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, list):
            return [FolderRule.model_validate(item) for item in raw]
    except (OSError, ValueError) as exc:
        logger.warning("Could not read folder rules from %s: %s", path, exc)
    return []


def save_folder_rules(rules: list[FolderRule], rules_file: Optional[Path] = None) -> None:
    """Persist smart folder rules to disk safely."""
    path = _resolve_rules_file(rules_file)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps([r.model_dump(mode="json") for r in rules], indent=2),
            encoding="utf-8",
        )
    except OSError as exc:
        logger.warning("Could not save folder rules to %s: %s", path, exc)


def delete_folder_rule(rule_id: str, rules_file: Optional[Path] = None) -> bool:
    """Delete a smart folder rule by ID (leaves audio files on disk untouched)."""
    rules = load_folder_rules(rules_file)
    kept = [r for r in rules if r.id != rule_id]
    if len(kept) == len(rules):
        return False
    save_folder_rules(kept, rules_file)
    return True


def rule_has_criteria(rule: FolderRule) -> bool:
    """Return True if a rule specifies at least one filter criterion."""
    return bool(
        rule.genres or rule.artists or rule.albums or rule.year is not None or rule.formats
    )


def rule_matches_track(
    rule: FolderRule,
    *,
    artists: list[str],
    album: str,
    genre: str,
    year: Optional[int],
    fmt: str,
) -> bool:
    """Check whether a track satisfies every configured criterion of a FolderRule."""
    if not rule_has_criteria(rule):
        return False

    if rule.genres:
        track_genre = (genre or "").strip().lower()
        if not track_genre or not any(g.strip().lower() in track_genre for g in rule.genres if g.strip()):
            return False

    if rule.artists:
        track_artists = [a.strip().lower() for a in artists if a.strip()]
        if not track_artists or not any(
            ra.strip().lower() in ta
            for ra in rule.artists
            if ra.strip()
            for ta in track_artists
        ):
            return False

    if rule.albums:
        track_album = (album or "").strip().lower()
        if not track_album or not any(a.strip().lower() in track_album for a in rule.albums if a.strip()):
            return False

    if rule.year is not None and year != rule.year:
        return False

    if rule.formats:
        track_fmt = (fmt or "").strip().lower().lstrip(".")
        allowed = {f.strip().lower().lstrip(".") for f in rule.formats if f.strip()}
        if track_fmt not in allowed:
            return False

    return True


def _fallback_parse_filename(stem: str) -> tuple[list[str], str]:
    if " - " in stem:
        left, right = stem.split(" - ", 1)
        artists = [a.strip() for a in left.split(",") if a.strip()]
        return artists or ["Unknown Artist"], right.strip() or stem
    return [], stem


def scan_library(base_dir: Path, rules_file: Optional[Path] = None) -> FolderLibraryResponse:
    """Scan all subfolders and audio files inside base_dir with Mutagen tag inspection."""
    base_dir.mkdir(parents=True, exist_ok=True)
    base_resolved = base_dir.resolve()
    rules = load_folder_rules(rules_file)
    rules_by_path = {r.relative_path: r for r in rules}

    folder_counts: dict[str, int] = {}
    tracks: list[LibraryTrackItem] = []
    genres_set: dict[str, str] = {}
    artists_set: dict[str, str] = {}
    albums_set: dict[str, str] = {}

    for dirpath, dirnames, filenames in os.walk(base_resolved):
        # Skip hidden directories (e.g. .git, .cache)
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        current = Path(dirpath)
        rel_dir = "" if current == base_resolved else current.relative_to(base_resolved).as_posix()
        if rel_dir:
            folder_counts.setdefault(rel_dir, 0)

        for fname in sorted(filenames):
            if fname.startswith("."):
                continue
            fpath = current / fname
            if fpath.suffix.lower() not in AUDIO_EXTENSIONS:
                continue
            rel_file = fpath.relative_to(base_resolved).as_posix()
            title = fpath.stem
            artists: list[str] = []
            album = ""
            genre = ""
            year: Optional[int] = None
            fmt = fpath.suffix.lower().lstrip(".")
            duration_sec: Optional[float] = None
            size_bytes = 0
            mtime_ns = 0
            try:
                st = fpath.stat()
                size_bytes = st.st_size
                mtime_ns = st.st_mtime_ns
            except OSError:
                pass

            cache_key = (str(fpath), mtime_ns, size_bytes)
            cached: Optional[
                tuple[str, list[str], str, str, Optional[int], str, Optional[float]]
            ] = None
            if mtime_ns > 0:
                with _TAG_SCAN_CACHE_LOCK:
                    cached = _TAG_SCAN_CACHE.get(cache_key)

            if cached is not None:
                title, cached_artists, album, genre, year, fmt, duration_sec = cached
                artists = list(cached_artists)
            else:
                try:
                    tags = read_embedded_tags(fpath)
                    title = tags.title or fpath.stem
                    artists = tags.artists or []
                    album = tags.album or ""
                    genre = tags.genre or ""
                    year = tags.year
                    fmt = tags.format or fmt
                    duration_sec = tags.duration_sec
                except Exception:  # noqa: BLE001
                    fb_artists, fb_title = _fallback_parse_filename(fpath.stem)
                    artists = fb_artists
                    title = fb_title

                if not artists:
                    fb_artists, _ = _fallback_parse_filename(fpath.stem)
                    if fb_artists:
                        artists = fb_artists

                if mtime_ns > 0:
                    with _TAG_SCAN_CACHE_LOCK:
                        if (
                            cache_key not in _TAG_SCAN_CACHE
                            and len(_TAG_SCAN_CACHE) >= _TAG_SCAN_CACHE_MAX_ENTRIES
                        ):
                            _TAG_SCAN_CACHE.pop(next(iter(_TAG_SCAN_CACHE)))
                        _TAG_SCAN_CACHE[cache_key] = (
                            title,
                            list(artists),
                            album,
                            genre,
                            year,
                            fmt,
                            duration_sec,
                        )

            tracks.append(
                LibraryTrackItem(
                    rel_path=rel_file,
                    folder=rel_dir,
                    filename=fname,
                    title=title,
                    artists=artists,
                    album=album,
                    genre=genre,
                    year=year,
                    format=fmt,
                    file_size_bytes=size_bytes,
                    duration_sec=duration_sec,
                )
            )
            if rel_dir:
                folder_counts[rel_dir] = folder_counts.get(rel_dir, 0) + 1
            if genre.strip():
                genres_set.setdefault(genre.strip().lower(), genre.strip())
            for art in artists:
                if art.strip():
                    artists_set.setdefault(art.strip().lower(), art.strip())
            if album.strip():
                albums_set.setdefault(album.strip().lower(), album.strip())

    # Ensure rule folders appear in the folder list even if empty or just created
    for rule_path in rules_by_path:
        folder_counts.setdefault(rule_path, 0)

    folders = [
        LibraryFolderInfo(
            name=rel.split("/")[-1],
            relative_path=rel,
            track_count=folder_counts[rel],
            rule=rules_by_path.get(rel),
        )
        for rel in sorted(folder_counts.keys(), key=lambda s: s.lower())
    ]

    return FolderLibraryResponse(
        base_dir=str(base_dir),
        folders=folders,
        tracks=tracks,
        rules=rules,
        available_genres=sorted(genres_set.values(), key=str.lower),
        available_artists=sorted(artists_set.values(), key=str.lower),
        available_albums=sorted(albums_set.values(), key=str.lower),
    )


def _unique_dest_path(target_dir: Path, filename: str) -> Path:
    candidate = target_dir / filename
    if not candidate.exists():
        return candidate
    stem = Path(filename).stem
    suffix = Path(filename).suffix
    idx = 2
    while True:
        alt = target_dir / f"{stem} ({idx}){suffix}"
        if not alt.exists():
            return alt
        idx += 1


def _transfer_single_file(src: Path, dest_dir: Path, action: FolderAction) -> tuple[Path, bool]:
    """Copy or move one audio file (plus matching .lrc sidecar). Returns (dest_path, skipped)."""
    if src.parent.resolve() == dest_dir.resolve():
        return src, True
    if action == "copy" and (dest_dir / src.name).exists():
        # Skip duplicate copy when identical filename already exists in playlist folder
        existing = dest_dir / src.name
        try:
            if existing.stat().st_size == src.stat().st_size:
                return existing, True
        except OSError:
            pass
    dest = _unique_dest_path(dest_dir, src.name)
    src_lrc = src.with_suffix(".lrc")
    dest_lrc = dest.with_suffix(".lrc")
    if action == "copy":
        shutil.copy2(str(src), str(dest))
        if src_lrc.exists() and not dest_lrc.exists():
            shutil.copy2(str(src_lrc), str(dest_lrc))
    else:
        shutil.move(str(src), str(dest))
        if src_lrc.exists():
            shutil.move(str(src_lrc), str(dest_lrc))
    return dest, False


def transfer_tracks(
    base_dir: Path,
    source_rel_paths: list[str],
    target_folder: str,
    action: FolderAction,
    *,
    update_history: bool = True,
) -> FolderOperationResponse:
    """Copy (duplicate) or move one or more library tracks into target_folder."""
    base_resolved = base_dir.resolve()
    norm_target = _normalize_rel_path(target_folder)
    dest_dir = _safe_resolve_inside(base_resolved, norm_target)
    dest_dir.mkdir(parents=True, exist_ok=True)

    processed = 0
    skipped = 0
    affected: list[str] = []
    history_map: dict[str, str] = {}

    seen_sources: set[str] = set()
    for rel_src in source_rel_paths:
        norm_src = _normalize_rel_path(rel_src)
        if not norm_src or norm_src in seen_sources:
            continue
        seen_sources.add(norm_src)
        src_path = _safe_resolve_inside(base_resolved, norm_src)
        if not src_path.exists() or not src_path.is_file():
            skipped += 1
            continue
        if src_path.suffix.lower() not in AUDIO_EXTENSIONS:
            skipped += 1
            continue
        dest_path, was_skipped = _transfer_single_file(src_path, dest_dir, action)
        if was_skipped:
            skipped += 1
            continue
        processed += 1
        affected.append(dest_path.relative_to(base_resolved).as_posix())
        if action == "move":
            history_map[str(src_path)] = str(dest_path)

    if history_map and update_history:
        update_history_paths(history_map)

    return FolderOperationResponse(
        folder=norm_target,
        action=action,
        processed=processed,
        skipped=skipped,
        affected_paths=affected,
    )


def create_folder_and_populate(
    base_dir: Path,
    req: CreateFolderRequest,
    *,
    rules_file: Optional[Path] = None,
) -> FolderOperationResponse:
    """Create a library folder, optionally save an auto-rule, and copy/move matching/selected tracks."""
    base_dir.mkdir(parents=True, exist_ok=True)
    parent_norm = _normalize_rel_path(req.parent_folder)
    safe_name = sanitize_folder_segment(req.name)
    rel_folder = f"{parent_norm}/{safe_name}" if parent_norm else safe_name
    target_dir = _safe_resolve_inside(base_dir, rel_folder)
    target_dir.mkdir(parents=True, exist_ok=True)

    genres = _clean_list(req.genres)
    artists = _clean_list(req.artists)
    albums = _clean_list(req.albums)
    formats = _clean_list([f.lower().lstrip(".") for f in req.formats])

    saved_rule: Optional[FolderRule] = None
    has_criteria = bool(genres or artists or albums or req.year is not None or formats)
    if has_criteria:
        rules = load_folder_rules(rules_file)
        existing_idx = next(
            (i for i, r in enumerate(rules) if r.relative_path == rel_folder),
            None,
        )
        saved_rule = FolderRule(
            id=rules[existing_idx].id if existing_idx is not None else uuid.uuid4().hex[:12],
            name=safe_name,
            relative_path=rel_folder,
            action=req.action,
            auto_apply=req.auto_apply,
            genres=genres,
            artists=artists,
            albums=albums,
            year=req.year,
            formats=formats,
            created_at=datetime.now(timezone.utc).isoformat(),
        )
        if existing_idx is not None:
            rules[existing_idx] = saved_rule
        else:
            rules.append(saved_rule)
        save_folder_rules(rules, rules_file)

    sources: list[str] = list(req.selected_tracks)
    if saved_rule is not None and req.apply_to_existing:
        snapshot = scan_library(base_dir, rules_file)
        for track in snapshot.tracks:
            if track.folder == rel_folder:
                continue
            if rule_matches_track(
                saved_rule,
                artists=track.artists,
                album=track.album,
                genre=track.genre,
                year=track.year,
                fmt=track.format,
            ):
                sources.append(track.rel_path)

    result = (
        transfer_tracks(base_dir, sources, rel_folder, req.action)
        if sources
        else FolderOperationResponse(folder=rel_folder, action=req.action)
    )
    result.rule = saved_rule
    return result


def sync_folder_rule(
    base_dir: Path,
    rule_id: str,
    *,
    rules_file: Optional[Path] = None,
) -> FolderOperationResponse:
    """Re-apply a saved smart folder rule against all current library tracks."""
    rules = load_folder_rules(rules_file)
    rule = next((r for r in rules if r.id == rule_id), None)
    if rule is None:
        raise FileNotFoundError(f"Folder rule '{rule_id}' not found.")
    _safe_resolve_inside(base_dir, rule.relative_path).mkdir(parents=True, exist_ok=True)
    snapshot = scan_library(base_dir, rules_file)
    matching = [
        t.rel_path
        for t in snapshot.tracks
        if t.folder != rule.relative_path
        and rule_matches_track(
            rule,
            artists=t.artists,
            album=t.album,
            genre=t.genre,
            year=t.year,
            fmt=t.format,
        )
    ]
    res = (
        transfer_tracks(base_dir, matching, rule.relative_path, rule.action)
        if matching
        else FolderOperationResponse(folder=rule.relative_path, action=rule.action)
    )
    res.rule = rule
    return res


def organize_library(base_dir: Path, req: OrganizeLibraryRequest) -> FolderOperationResponse:
    """Bulk-organize tracks into Artist/Album, Artist, Album, or Genre subfolders."""
    snapshot = scan_library(base_dir)
    processed = 0
    skipped = 0
    affected: list[str] = []

    for track in snapshot.tracks:
        if req.only_root and track.folder:
            continue
        primary_artist = sanitize_folder_segment(track.artists[0]) if track.artists else "Unknown Artist"
        album_name = sanitize_folder_segment(track.album) if track.album else "Unknown Album"
        genre_name = sanitize_folder_segment(track.genre) if track.genre else "Unknown Genre"

        if req.mode == "artist":
            target = primary_artist
        elif req.mode == "album":
            target = album_name
        elif req.mode == "genre":
            target = genre_name
        else:
            target = f"{primary_artist}/{album_name}"

        res = transfer_tracks(base_dir, [track.rel_path], target, req.action)
        processed += res.processed
        skipped += res.skipped
        affected.extend(res.affected_paths)

    return FolderOperationResponse(
        folder="",
        action=req.action,
        processed=processed,
        skipped=skipped,
        affected_paths=affected,
    )


def apply_rules_to_downloaded_file(
    base_dir: Path,
    file_path: Path,
    meta: TrackMetadata,
    fmt: AudioFormat,
    *,
    rules_file: Optional[Path] = None,
) -> Path:
    """Automatically apply matching auto_apply copy/move folder rules to a downloaded track."""
    rules = [r for r in load_folder_rules(rules_file) if r.auto_apply and rule_has_criteria(r)]
    if not rules or not file_path.exists():
        return file_path

    matching = [
        r
        for r in rules
        if rule_matches_track(
            r,
            artists=meta.artists,
            album=meta.album,
            genre=meta.genre,
            year=meta.year,
            fmt=fmt.value,
        )
    ]
    if not matching:
        return file_path

    # Copy rules run first so playlist folders always receive duplicates before any move rule.
    for rule in matching:
        if rule.action != "copy":
            continue
        dest_dir = _safe_resolve_inside(base_dir, rule.relative_path)
        dest_dir.mkdir(parents=True, exist_ok=True)
        _transfer_single_file(file_path, dest_dir, "copy")

    final_path = file_path
    move_rule = next((r for r in matching if r.action == "move"), None)
    if move_rule is not None:
        dest_dir = _safe_resolve_inside(base_dir, move_rule.relative_path)
        dest_dir.mkdir(parents=True, exist_ok=True)
        moved_path, _ = _transfer_single_file(file_path, dest_dir, "move")
        final_path = moved_path

    return final_path


def find_duplicate_tracks(
    base_dir: Path,
    *,
    rules_file: Optional[Path] = None,
) -> DuplicatesScanResponse:
    """Scan the library and group tracks sharing the same primary artist and title."""
    snapshot = scan_library(base_dir, rules_file)
    buckets: dict[tuple[str, str], list[LibraryTrackItem]] = {}
    for track in snapshot.tracks:
        title_norm = track.title.strip().lower()
        if not title_norm:
            continue
        artist_norm = (track.artists[0].strip().lower() if track.artists else "")
        buckets.setdefault((artist_norm, title_norm), []).append(track)

    groups: list[DuplicateGroup] = []
    total_dups = 0
    total_reclaimable = 0

    for (artist_norm, title_norm), tracks in sorted(buckets.items()):
        if len(tracks) < 2:
            continue
        sorted_tracks = sorted(tracks, key=lambda t: (t.folder.lower(), t.filename.lower()))
        folders_seen = [t.folder for t in sorted_tracks]
        same_folder = len(folders_seen) != len(set(folders_seen))
        sizes_desc = sorted((t.file_size_bytes for t in sorted_tracks), reverse=True)
        reclaimable = sum(sizes_desc[1:])
        total_dups += len(sorted_tracks) - 1
        total_reclaimable += reclaimable

        first = sorted_tracks[0]
        groups.append(
            DuplicateGroup(
                key=f"{artist_norm}::{title_norm}",
                title=first.title,
                artist=first.artists[0] if first.artists else "Unknown Artist",
                same_folder=same_folder,
                reclaimable_bytes=reclaimable,
                items=[
                    DuplicateTrackItem(
                        rel_path=t.rel_path,
                        folder=t.folder,
                        filename=t.filename,
                        format=t.format,
                        file_size_bytes=t.file_size_bytes,
                        bitrate_kbps=None,
                    )
                    for t in sorted_tracks
                ],
            )
        )

    groups.sort(key=lambda g: (not g.same_folder, -g.reclaimable_bytes, g.artist.lower()))
    return DuplicatesScanResponse(
        root_dir=str(base_dir.expanduser().resolve(strict=False)),
        groups=groups,
        total_duplicate_files=total_dups,
        reclaimable_bytes=total_reclaimable,
    )


def delete_library_tracks(
    base_dir: Path,
    source_paths: list[str],
) -> FolderOperationResponse:
    """Safely delete selected audio files (and matching .lrc sidecars) inside base_dir."""
    base_resolved = base_dir.expanduser().resolve(strict=False)
    processed = 0
    skipped = 0
    affected: list[str] = []
    seen: set[str] = set()

    for raw_rel in source_paths:
        norm = _normalize_rel_path(raw_rel)
        if not norm or norm in seen:
            continue
        seen.add(norm)
        target = _safe_resolve_inside(base_resolved, norm)
        if not target.exists() or not target.is_file():
            skipped += 1
            continue
        if target.suffix.lower() not in AUDIO_EXTENSIONS:
            skipped += 1
            continue
        target.unlink()
        lrc = target.with_suffix(".lrc")
        if lrc.exists() and lrc.is_file():
            lrc.unlink()
        processed += 1
        affected.append(norm)

    return FolderOperationResponse(
        folder="",
        action="move",
        processed=processed,
        skipped=skipped,
        affected_paths=affected,
    )


def update_library_track_tags(
    base_dir: Path,
    req: UpdateFileTagsRequest,
) -> AudioTagsResponse:
    """Edit embedded Mutagen tags in-place on a library audio file safely inside base_dir."""
    base_resolved = base_dir.expanduser().resolve(strict=False)
    norm = _normalize_rel_path(req.rel_path)
    if not norm:
        raise ValueError("Please specify a valid audio file path.")
    target = _safe_resolve_inside(base_resolved, norm)
    if not target.exists() or not target.is_file():
        raise FileNotFoundError(f"Audio file not found: {norm}")
    if target.suffix.lower() not in AUDIO_EXTENSIONS:
        raise ValueError(f"Unsupported audio format: {target.suffix}")

    existing = read_embedded_tags(target)
    existing_lyrics = read_embedded_lyrics(target)

    new_cover_bytes: Optional[bytes] = None
    cover_url = (req.cover_url or "").strip() or None
    if cover_url:
        if not is_safe_public_http_url(cover_url):
            raise ValueError("Cover art URL must be a public http/https URL.")
        new_cover_bytes = _fetch_cover_bytes(cover_url)
        if new_cover_bytes is None:
            raise ValueError("Could not download cover artwork from that URL.")

    artists = [a.strip() for a in req.artists if a.strip()]
    meta = TrackMetadata(
        id=norm,
        title=req.title.strip(),
        artists=artists,
        album=req.album.strip(),
        album_artist=req.album_artist.strip(),
        year=req.year,
        track_number=req.track_number,
        total_tracks=req.total_tracks,
        disc_number=existing.disc_number,
        total_discs=existing.total_discs,
        genre=req.genre.strip(),
        label=req.label.strip(),
        isrc=(req.isrc or "").strip() or None,
        cover_url=cover_url,
        musicbrainz_recording_id=(
            (req.musicbrainz_recording_id or "").strip() or existing.musicbrainz_recording_id
        ),
        musicbrainz_album_id=(
            (req.musicbrainz_album_id or "").strip() or existing.musicbrainz_album_id
        ),
        musicbrainz_artist_id=(
            (req.musicbrainz_artist_id or "").strip() or existing.musicbrainz_artist_id
        ),
        musicbrainz_release_group_id=(
            (req.musicbrainz_release_group_id or "").strip()
            or existing.musicbrainz_release_group_id
        ),
    )
    embed_metadata(
        target,
        meta,
        cover_bytes=new_cover_bytes,
        lyrics=existing_lyrics,
        clear_empty=True,
    )
    return read_embedded_tags(target)


def _codec_args_for_format(target_format: AudioFormat, bitrate: str) -> tuple[str, list[str]]:
    clean_br = (bitrate or "auto").strip().lower()
    if target_format == AudioFormat.flac:
        return ".flac", ["-vn", "-c:a", "flac", "-compression_level", "5"]
    if target_format == AudioFormat.alac:
        return ".m4a", ["-vn", "-c:a", "alac"]
    if target_format == AudioFormat.wav:
        return ".wav", ["-vn", "-c:a", "pcm_s16le"]
    if target_format == AudioFormat.mp3:
        br = "320k" if clean_br == "auto" else clean_br
        return ".mp3", ["-vn", "-c:a", "libmp3lame", "-b:a", br]
    if target_format == AudioFormat.opus:
        br = "192k" if clean_br == "auto" else clean_br
        return ".opus", ["-vn", "-c:a", "libopus", "-b:a", br]
    br = "256k" if clean_br == "auto" else clean_br
    return ".m4a", ["-vn", "-c:a", "aac", "-b:a", br]


def convert_library_tracks(
    base_dir: Path,
    req: ConvertTracksRequest,
) -> ConvertTracksResponse:
    """Transcode selected library tracks to target_format via bundled FFmpeg, preserving tags/art/lyrics."""
    ffmpeg_path, _ = resolve_ffmpeg_path()
    if not ffmpeg_path:
        raise RuntimeError(
            "FFmpeg was not found (neither system nor bundled). Reinstall NeedleDrop or install FFmpeg."
        )

    base_resolved = base_dir.expanduser().resolve(strict=False)
    out_folder_norm = _normalize_rel_path(req.output_folder) if req.output_folder.strip() else ""
    explicit_dest_dir: Optional[Path] = None
    if out_folder_norm:
        explicit_dest_dir = _safe_resolve_inside(base_resolved, out_folder_norm)
        explicit_dest_dir.mkdir(parents=True, exist_ok=True)

    target_ext, codec_args = _codec_args_for_format(req.target_format, req.bitrate)

    converted = 0
    skipped = 0
    failed = 0
    output_paths: list[str] = []
    errors: list[str] = []
    history_map: dict[str, str] = {}
    seen: set[str] = set()

    for raw_rel in req.source_paths:
        norm = _normalize_rel_path(raw_rel)
        if not norm or norm in seen:
            continue
        seen.add(norm)
        src = _safe_resolve_inside(base_resolved, norm)
        if not src.exists() or not src.is_file() or src.suffix.lower() not in AUDIO_EXTENSIONS:
            skipped += 1
            continue

        dest_dir = explicit_dest_dir if explicit_dest_dir is not None else src.parent
        dest_dir.mkdir(parents=True, exist_ok=True)
        same_ext = src.suffix.lower() == target_ext
        same_dir = src.parent.resolve(strict=False) == dest_dir.resolve(strict=False)
        if same_ext and same_dir and not req.normalize_audio:
            skipped += 1
            continue

        existing_tags: Optional[AudioTagsResponse] = None
        existing_cover: Optional[bytes] = None
        existing_lyrics: Optional[str] = None
        try:
            existing_tags = read_embedded_tags(src)
        except Exception:  # noqa: BLE001
            pass
        existing_cover_tuple = read_embedded_cover(src)
        if existing_cover_tuple is not None:
            existing_cover = existing_cover_tuple[0]
        existing_lyrics = read_embedded_lyrics(src)

        tmp_out = dest_dir / f".{src.stem}.conv_{uuid.uuid4().hex[:6]}{target_ext}"
        cmd = [ffmpeg_path, "-y", "-i", str(src)]
        if req.normalize_audio:
            cmd.extend(["-af", "loudnorm=I=-14:TP=-1.5:LRA=11"])
        cmd.extend(codec_args)
        cmd.append(str(tmp_out))

        try:
            subprocess.run(cmd, check=True, capture_output=True, timeout=180)
            if not tmp_out.exists() or tmp_out.stat().st_size == 0:
                raise RuntimeError("FFmpeg produced an empty output file.")

            desired_name = f"{src.stem}{target_ext}"
            if not req.keep_originals and same_ext and same_dir:
                final_dest = src
                tmp_out.replace(final_dest)
            elif not req.keep_originals:
                candidate = dest_dir / desired_name
                final_dest = candidate if (not candidate.exists() or candidate == src) else _unique_dest_path(dest_dir, desired_name)
                tmp_out.replace(final_dest)
            else:
                final_dest = _unique_dest_path(dest_dir, desired_name)
                tmp_out.replace(final_dest)

            # Re-embed tags, cover art, and full lyrics into converted file
            if existing_tags is not None and final_dest.suffix.lower() in {
                ".flac",
                ".mp3",
                ".m4a",
                ".mp4",
                ".opus",
                ".wav",
            }:
                meta = TrackMetadata(
                    id=final_dest.name,
                    title=existing_tags.title or src.stem,
                    artists=existing_tags.artists,
                    album=existing_tags.album,
                    album_artist=existing_tags.album_artist,
                    year=existing_tags.year,
                    track_number=existing_tags.track_number,
                    total_tracks=existing_tags.total_tracks,
                    disc_number=existing_tags.disc_number,
                    total_discs=existing_tags.total_discs,
                    genre=existing_tags.genre,
                    label=existing_tags.label,
                    isrc=existing_tags.isrc,
                    musicbrainz_recording_id=existing_tags.musicbrainz_recording_id,
                    musicbrainz_album_id=existing_tags.musicbrainz_album_id,
                    musicbrainz_artist_id=existing_tags.musicbrainz_artist_id,
                    musicbrainz_release_group_id=existing_tags.musicbrainz_release_group_id,
                )
                try:
                    embed_metadata(
                        final_dest,
                        meta,
                        cover_bytes=existing_cover,
                        lyrics=existing_lyrics,
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Could not re-embed tags on %s: %s", final_dest, exc)

            # Copy or move matching .lrc sidecar
            src_lrc = src.with_suffix(".lrc")
            dest_lrc = final_dest.with_suffix(".lrc")
            if src_lrc.exists() and src_lrc.resolve(strict=False) != dest_lrc.resolve(strict=False):
                try:
                    if req.keep_originals:
                        if not dest_lrc.exists():
                            shutil.copy2(str(src_lrc), str(dest_lrc))
                    else:
                        shutil.move(str(src_lrc), str(dest_lrc))
                except OSError:
                    pass

            if not req.keep_originals and final_dest.resolve(strict=False) != src.resolve(strict=False):
                try:
                    src.unlink()
                except OSError:
                    pass
                history_map[str(src)] = str(final_dest)

            converted += 1
            output_paths.append(final_dest.relative_to(base_resolved).as_posix())
        except Exception as exc:  # noqa: BLE001
            if tmp_out.exists():
                try:
                    tmp_out.unlink()
                except OSError:
                    pass
            failed += 1
            errors.append(f"{src.name}: {exc}")

    if history_map:
        update_history_paths(history_map)

    return ConvertTracksResponse(
        converted=converted,
        skipped=skipped,
        failed=failed,
        target_format=req.target_format,
        output_paths=output_paths,
        errors=errors,
    )


def rename_library_folder(
    base_dir: Path,
    folder: str,
    new_name: str,
    *,
    rules_file: Optional[Path] = None,
) -> FolderOperationResponse:
    """Rename a library subfolder and update matching smart folder rules and history paths."""
    base_resolved = base_dir.expanduser().resolve(strict=False)
    old_rel = _normalize_rel_path(folder)
    if not old_rel:
        raise ValueError("Cannot rename the library root folder.")
    if (
        "/" in new_name
        or "\\" in new_name
        or "\x00" in new_name
        or new_name.strip() in {"", ".", ".."}
    ):
        raise ValueError("New folder name cannot contain path separators or traversal segments.")
    safe_new = sanitize_folder_segment(new_name)
    parent = "/".join(old_rel.split("/")[:-1])
    new_rel = f"{parent}/{safe_new}" if parent else safe_new

    src_dir = _safe_resolve_inside(base_resolved, old_rel)
    dest_dir = _safe_resolve_inside(base_resolved, new_rel)
    if not src_dir.exists() or not src_dir.is_dir():
        raise FileNotFoundError(f"Folder not found: {old_rel}")
    if src_dir.resolve(strict=False) == dest_dir.resolve(strict=False):
        return FolderOperationResponse(folder=new_rel, action="move", processed=0, skipped=0)
    if dest_dir.exists():
        raise ValueError(f"A folder named '{new_rel}' already exists.")

    # Snapshot audio files inside src_dir before renaming for history rewriting
    moved_map: dict[str, str] = {}
    affected: list[str] = []
    for item in src_dir.rglob("*"):
        if item.is_file() and item.suffix.lower() in AUDIO_EXTENSIONS:
            rel_inside = item.relative_to(src_dir)
            new_path = dest_dir / rel_inside
            moved_map[str(item)] = str(new_path)
            affected.append(new_path.relative_to(base_resolved).as_posix())

    src_dir.rename(dest_dir)
    if moved_map:
        update_history_paths(moved_map)

    rules = load_folder_rules(rules_file)
    rules_changed = False
    for rule in rules:
        if rule.relative_path == old_rel:
            rule.relative_path = new_rel
            rule.name = safe_new
            rules_changed = True
        elif rule.relative_path.startswith(f"{old_rel}/"):
            suffix = rule.relative_path[len(old_rel) :]
            rule.relative_path = f"{new_rel}{suffix}"
            rules_changed = True
    if rules_changed:
        save_folder_rules(rules, rules_file)

    return FolderOperationResponse(
        folder=new_rel,
        action="move",
        processed=len(affected),
        skipped=0,
        affected_paths=affected,
    )


def delete_empty_folder(
    base_dir: Path,
    folder: str,
    *,
    rules_file: Optional[Path] = None,
) -> dict[str, Any]:
    """Delete an empty subfolder inside base_dir (rejects root or non-empty folders)."""
    base_resolved = base_dir.expanduser().resolve(strict=False)
    norm_folder = _normalize_rel_path(folder)
    if not norm_folder:
        raise ValueError("Cannot delete the library root folder.")
    target_dir = _safe_resolve_inside(base_resolved, norm_folder)
    if not target_dir.exists() or not target_dir.is_dir():
        raise FileNotFoundError(f"Folder not found: {norm_folder}")

    for item in target_dir.rglob("*"):
        if item.is_file() and not item.name.startswith("."):
            raise ValueError("Folder is not empty — move or delete its tracks first.")

    shutil.rmtree(target_dir)

    rules = load_folder_rules(rules_file)
    kept = [r for r in rules if r.relative_path != norm_folder and not r.relative_path.startswith(f"{norm_folder}/")]
    if len(kept) != len(rules):
        save_folder_rules(kept, rules_file)

    return {"deleted": True, "folder": norm_folder}


def export_folder_m3u(
    base_dir: Path,
    folder: str = "__all__",
    *,
    rules_file: Optional[Path] = None,
) -> str:
    """Export tracks in the active library (or a specific subfolder) as an #EXTM3U playlist."""
    snapshot = scan_library(base_dir, rules_file)
    norm_folder = "" if folder == "" else (folder if folder == "__all__" else _normalize_rel_path(folder))
    base_resolved = base_dir.expanduser().resolve(strict=False)

    lines = ["#EXTM3U"]
    for track in snapshot.tracks:
        if norm_folder == "":
            if track.folder != "":
                continue
        elif norm_folder != "__all__":
            if track.folder != norm_folder and not track.folder.startswith(f"{norm_folder}/"):
                continue

        duration = -1
        if track.duration_sec is not None:
            duration = int(round(track.duration_sec))
        else:
            try:
                tags = read_embedded_tags(_safe_resolve_inside(base_resolved, track.rel_path))
                if tags.duration_sec is not None:
                    duration = int(round(tags.duration_sec))
            except Exception:  # noqa: BLE001
                pass

        artist_str = ", ".join(track.artists) if track.artists else "Unknown Artist"
        label = f"{artist_str} - {track.title or Path(track.filename).stem}"
        lines.append(f"#EXTINF:{duration},{label}")
        lines.append(track.rel_path)

    return "\n".join(lines) + "\n"

