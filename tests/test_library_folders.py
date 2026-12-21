"""Offline unit and API tests for Manage Folders, smart playlist rules, and Windows icon format."""

from __future__ import annotations

import struct
import wave
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from needledrop.downloader import append_history, clear_history, embed_metadata, load_history
from needledrop.library import (
    _safe_resolve_inside,
    apply_rules_to_downloaded_file,
    create_folder_and_populate,
    delete_folder_rule,
    organize_library,
    scan_library,
    sync_folder_rule,
    transfer_tracks,
)
from needledrop.models import (
    AudioFormat,
    CreateFolderRequest,
    HistoryEntry,
    OrganizeLibraryRequest,
    TrackMetadata,
)
from needledrop.server import app, download_manager


def _create_tagged_wav(
    path: Path,
    *,
    title: str,
    artists: list[str],
    album: str,
    genre: str,
    year: int = 2026,
    lrc: str | None = None,
) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(8000)
        wf.writeframes(struct.pack("<" + "h" * 800, *([0] * 800)))
    embed_metadata(
        path,
        TrackMetadata(
            id=f"id-{path.stem}",
            title=title,
            artists=artists,
            album=album,
            genre=genre,
            year=year,
        ),
    )
    if lrc is not None:
        path.with_suffix(".lrc").write_text(lrc, encoding="utf-8")
    return path


def test_safe_resolve_inside_blocks_traversal(tmp_path: Path) -> None:
    lib = tmp_path / "library"
    lib.mkdir()
    assert _safe_resolve_inside(lib, "Rock/Song.wav") == (lib / "Rock" / "Song.wav").resolve()
    assert _safe_resolve_inside(lib, "") == lib.resolve()

    for bad in ("../secret.wav", "Rock/../../etc/passwd", "/etc/passwd", "C:\\Windows\\cmd.exe", "bad\x00name"):
        with pytest.raises(ValueError):
            _safe_resolve_inside(lib, bad)


def test_scan_library_and_copy_rule_playlist(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    lib = tmp_path / "music"
    rules_file = tmp_path / "folder_rules.json"
    monkeypatch.setattr("needledrop.library.FOLDER_RULES_FILE", rules_file)

    _create_tagged_wav(
        lib / "Harborline" / "Midnight Tape" / "Analog Horizons.wav",
        title="Analog Horizons",
        artists=["Harborline"],
        album="Midnight Tape",
        genre="Downtempo",
        lrc="[00:01.00] Warm tape",
    )
    _create_tagged_wav(
        lib / "Sora Vale" / "Neon Drift" / "Pulse Runner.wav",
        title="Pulse Runner",
        artists=["Sora Vale"],
        album="Neon Drift",
        genre="Synthwave",
    )

    snap = scan_library(lib, rules_file)
    assert len(snap.tracks) == 2
    assert "Downtempo" in snap.available_genres
    assert "Synthwave" in snap.available_genres
    assert "Harborline" in snap.available_artists
    assert "Sora Vale" in snap.available_artists

    res = create_folder_and_populate(
        lib,
        CreateFolderRequest(
            name="Chill Mix",
            action="copy",
            genres=["Downtempo"],
            auto_apply=True,
            apply_to_existing=True,
        ),
        rules_file=rules_file,
    )
    assert res.folder == "Chill Mix"
    assert res.processed == 1
    assert res.rule is not None and res.rule.action == "copy"
    # Original album copy remains intact AND playlist folder receives duplicate + sidecar .lrc
    assert (lib / "Harborline" / "Midnight Tape" / "Analog Horizons.wav").exists()
    assert (lib / "Chill Mix" / "Analog Horizons.wav").exists()
    assert (lib / "Chill Mix" / "Analog Horizons.lrc").exists()
    assert not (lib / "Chill Mix" / "Pulse Runner.wav").exists()

    # Delete rule leaves files intact
    assert delete_folder_rule(res.rule.id, rules_file) is True
    assert (lib / "Chill Mix" / "Analog Horizons.wav").exists()


def test_move_mode_updates_history_and_manual_multi_album(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lib = tmp_path / "music"
    rules_file = tmp_path / "folder_rules.json"
    hist_file = tmp_path / "history.json"
    monkeypatch.setattr("needledrop.library.FOLDER_RULES_FILE", rules_file)
    monkeypatch.setattr("needledrop.downloader.HISTORY_FILE", hist_file)

    t1 = _create_tagged_wav(
        lib / "Album A" / "One.wav",
        title="One",
        artists=["Artist A"],
        album="Album A",
        genre="Jazz",
        lrc="[00:02.00] Jazz line",
    )
    _create_tagged_wav(
        lib / "Album B" / "Two.wav",
        title="Two",
        artists=["Artist B"],
        album="Album B",
        genre="Rock",
    )

    clear_history()
    append_history(
        HistoryEntry(
            id="h1",
            title="One",
            artists=["Artist A"],
            album="Album A",
            format=AudioFormat.wav,
            file_path=str(t1),
            output_filename="One.wav",
        )
    )

    res = create_folder_and_populate(
        lib,
        CreateFolderRequest(
            name="Favorites",
            action="move",
            selected_tracks=["Album A/One.wav", "Album B/Two.wav"],
        ),
        rules_file=rules_file,
    )
    assert res.processed == 2
    assert not t1.exists()
    assert not (lib / "Album A" / "One.lrc").exists()
    assert (lib / "Favorites" / "One.wav").exists()
    assert (lib / "Favorites" / "One.lrc").exists()
    assert (lib / "Favorites" / "Two.wav").exists()

    updated_hist = load_history()
    assert updated_hist[0].file_path == str((lib / "Favorites" / "One.wav").resolve())


def test_auto_apply_rules_on_new_download(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    lib = tmp_path / "music"
    rules_file = tmp_path / "folder_rules.json"
    monkeypatch.setattr("needledrop.library.FOLDER_RULES_FILE", rules_file)

    create_folder_and_populate(
        lib,
        CreateFolderRequest(
            name="Electronic Playlist",
            action="copy",
            genres=["Electronic"],
            auto_apply=True,
        ),
        rules_file=rules_file,
    )
    create_folder_and_populate(
        lib,
        CreateFolderRequest(
            name="Electronic",
            parent_folder="Archive",
            action="move",
            artists=["Harborline"],
            auto_apply=True,
        ),
        rules_file=rules_file,
    )

    dl = _create_tagged_wav(
        lib / "New Track.wav",
        title="New Track",
        artists=["Harborline"],
        album="Singles",
        genre="Electronic",
    )
    final = apply_rules_to_downloaded_file(
        lib,
        dl,
        TrackMetadata(id="n1", title="New Track", artists=["Harborline"], genre="Electronic"),
        AudioFormat.wav,
        rules_file=rules_file,
    )
    assert (lib / "Electronic Playlist" / "New Track.wav").exists()
    assert final == (lib / "Archive" / "Electronic" / "New Track.wav").resolve()
    assert final.exists()
    assert not dl.exists()


def test_organize_library_by_artist_album_and_genre(tmp_path: Path) -> None:
    lib = tmp_path / "music"
    _create_tagged_wav(
        lib / "Loose Song.wav",
        title="Loose Song",
        artists=["Sora Vale"],
        album="Night Sky",
        genre="Ambient",
    )
    res = organize_library(
        lib,
        OrganizeLibraryRequest(mode="artist_album", action="move", only_root=True),
    )
    assert res.processed == 1
    assert (lib / "Sora Vale" / "Night Sky" / "Loose Song.wav").exists()

    res2 = organize_library(
        lib,
        OrganizeLibraryRequest(mode="genre", action="copy", only_root=False),
    )
    assert res2.processed == 1
    assert (lib / "Ambient" / "Loose Song.wav").exists()


def test_folders_api_endpoints_and_audio_security(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lib = tmp_path / "api_music"
    rules_file = tmp_path / "folder_rules.json"
    hist_file = tmp_path / "history.json"
    monkeypatch.setattr("needledrop.library.FOLDER_RULES_FILE", rules_file)
    monkeypatch.setattr("needledrop.downloader.HISTORY_FILE", hist_file)
    monkeypatch.setattr(download_manager, "base_dir", lib)

    _create_tagged_wav(
        lib / "Artist X" / "Song X.wav",
        title="Song X",
        artists=["Artist X"],
        album="Album X",
        genre="Indie",
    )

    client = TestClient(app)

    listing = client.get("/api/folders")
    assert listing.status_code == 200
    body = listing.json()
    assert len(body["tracks"]) == 1
    assert body["available_genres"] == ["Indie"]

    created = client.post(
        "/api/folders",
        json={
            "name": "Indie Vibes",
            "action": "copy",
            "genres": ["Indie"],
            "auto_apply": True,
            "apply_to_existing": True,
        },
    )
    assert created.status_code == 200
    rule_id = created.json()["rule"]["id"]
    assert created.json()["processed"] == 1

    synced = client.post(f"/api/folders/rules/{rule_id}/sync")
    assert synced.status_code == 200
    assert synced.json()["skipped"] == 1

    transferred = client.post(
        "/api/folders/transfer",
        json={
            "source_paths": ["Artist X/Song X.wav"],
            "target_folder": "Custom Picks",
            "action": "copy",
        },
    )
    assert transferred.status_code == 200
    assert transferred.json()["processed"] == 1

    assert client.get("/api/folders/audio", params={"path": "Custom Picks/Song X.wav"}).status_code == 200
    assert client.get("/api/folders/audio", params={"path": "../secret.wav"}).status_code == 400
    assert client.get("/api/folders/audio", params={"path": "missing.wav"}).status_code == 404

    assert client.delete(f"/api/folders/rules/{rule_id}").status_code == 200
    assert client.delete(f"/api/folders/rules/{rule_id}").status_code == 404


def test_windows_ico_is_bmp_encoded() -> None:
    ico_path = Path("packaging/icons/needledrop.ico")
    assert ico_path.exists()
    raw = ico_path.read_bytes()
    # ICONDIR header: reserved=0, type=1, count>=6
    reserved, ico_type, count = struct.unpack_from("<HHH", raw, 0)
    assert reserved == 0 and ico_type == 1 and count >= 6
    # Verify classic DIB/BMP BITMAPINFOHEADER (size 40) on small icons instead of PNG magic
    for i in range(count):
        width, height, _, _, _, _, size, offset = struct.unpack_from("<BBBBHHII", raw, 6 + i * 16)
        payload = raw[offset : offset + 8]
        assert not payload.startswith(b"\x89PNG"), f"ICO frame {i} ({width}x{height}) must be BMP-encoded for .NET Icon()"
    with Image.open(ico_path) as im:
        sizes = im.info.get("sizes", set())
        assert (16, 16) in sizes and (32, 32) in sizes and (256, 256) in sizes


def test_find_duplicates_and_safe_delete_api(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from needledrop.library import delete_library_tracks, find_duplicate_tracks

    lib = tmp_path / "dup_music"
    monkeypatch.setattr(download_manager, "base_dir", lib)

    # Same-folder duplicate
    _create_tagged_wav(
        lib / "Artist A" / "Track One.wav",
        title="Track One",
        artists=["Artist A"],
        album="Album A",
        genre="Pop",
    )
    _create_tagged_wav(
        lib / "Artist A" / "Track One (1).wav",
        title="Track One",
        artists=["Artist A"],
        album="Album A",
        genre="Pop",
    )
    (lib / "Artist A" / "Track One (1).lrc").write_text("[00:01.00] lyric", encoding="utf-8")

    # Cross-folder playlist copy
    _create_tagged_wav(
        lib / "Album B" / "Track Two.wav",
        title="Track Two",
        artists=["Artist B"],
        album="Album B",
        genre="Rock",
    )
    _create_tagged_wav(
        lib / "Playlist" / "Track Two.wav",
        title="Track Two",
        artists=["Artist B"],
        album="Album B",
        genre="Rock",
    )

    scan = find_duplicate_tracks(lib)
    assert len(scan.groups) == 2
    assert scan.total_duplicate_files == 2
    # Same-folder group sorted first
    assert scan.groups[0].same_folder is True
    assert scan.groups[0].title == "Track One"
    assert scan.groups[1].same_folder is False
    assert scan.groups[1].title == "Track Two"

    # Traversal attempt rejected
    with pytest.raises(ValueError):
        delete_library_tracks(lib, ["../outside.wav"])

    client = TestClient(app)
    res = client.get("/api/folders/duplicates")
    assert res.status_code == 200
    assert len(res.json()["groups"]) == 2

    del_bad = client.post("/api/folders/delete", json={"source_paths": ["../escape.wav"]})
    assert del_bad.status_code == 400

    del_ok = client.post(
        "/api/folders/delete",
        json={"source_paths": ["Artist A/Track One (1).wav"]},
    )
    assert del_ok.status_code == 200
    assert del_ok.json()["processed"] == 1
    assert not (lib / "Artist A" / "Track One (1).wav").exists()
    assert not (lib / "Artist A" / "Track One (1).lrc").exists()
    assert (lib / "Artist A" / "Track One.wav").exists()
