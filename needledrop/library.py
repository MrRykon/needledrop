"""Manage music library folders, move/duplicate playlists, and auto-organizing rules."""

from __future__ import annotations

import json
import logging
import os
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from needledrop.config.paths import get_app_paths
from needledrop.downloader import (
    read_embedded_tags,
    sanitize_filename,
    update_history_paths,
)
from needledrop.models import (
    AudioFormat,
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
)

logger = logging.getLogger(__name__)

FOLDER_RULES_FILE = get_app_paths().config_dir / "folder_rules.json"
AUDIO_EXTENSIONS = {".flac", ".mp3", ".wav", ".m4a", ".alac", ".aac", ".opus", ".ogg"}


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
            try:
                tags = read_embedded_tags(fpath)
                title = tags.title or fpath.stem
                artists = tags.artists or []
                album = tags.album or ""
                genre = tags.genre or ""
                year = tags.year
                fmt = tags.format or fmt
            except Exception:  # noqa: BLE001
                fb_artists, fb_title = _fallback_parse_filename(fpath.stem)
                artists = fb_artists
                title = fb_title

            if not artists:
                fb_artists, _ = _fallback_parse_filename(fpath.stem)
                if fb_artists:
                    artists = fb_artists

            try:
                size_bytes = fpath.stat().st_size
            except OSError:
                size_bytes = 0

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
