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


def _make_png_bytes() -> bytes:
    import io

    buf = io.BytesIO()
    Image.new("RGB", (16, 16), color=(232, 98, 58)).save(buf, format="PNG")
    return buf.getvalue()


def test_in_place_tag_editing_and_cover_serving(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from needledrop.downloader import read_embedded_cover, read_embedded_lyrics, read_embedded_tags
    from needledrop.library import update_library_track_tags
    from needledrop.models import UpdateFileTagsRequest

    lib = tmp_path / "lib"
    wav_path = _create_tagged_wav(
        lib / "Album" / "Song.wav",
        title="Original Title",
        artists=["Artist One"],
        album="First Album",
        genre="Rock",
        year=2025,
    )
    png = _make_png_bytes()
    embed_metadata(
        wav_path,
        TrackMetadata(
            id="orig",
            title="Original Title",
            artists=["Artist One"],
            album="First Album",
            genre="Rock",
            year=2025,
            isrc="USXX11111111",
        ),
        cover_bytes=png,
        lyrics="[00:01.00] Keep these lyrics intact",
    )

    monkeypatch.setattr(download_manager, "base_dir", lib)
    client = TestClient(app)

    # Serve embedded cover
    cov_res = client.get("/api/folders/cover", params={"path": "Album/Song.wav"})
    assert cov_res.status_code == 200
    assert cov_res.headers["content-type"].startswith("image/")
    assert cov_res.content == png

    # Reject traversal and SSRF cover URL
    assert client.get("/api/folders/tags", params={"path": "../secret.wav"}).status_code == 400
    bad_ssrf = client.post(
        "/api/folders/tags",
        json={"rel_path": "Album/Song.wav", "title": "X", "cover_url": "http://127.0.0.1/evil.png"},
    )
    assert bad_ssrf.status_code == 400

    # Read tags & update tags in-place (clearing genre/isrc, updating title/artists/album)
    get_res = client.get("/api/folders/tags", params={"path": "Album/Song.wav"})
    assert get_res.status_code == 200
    assert get_res.json()["title"] == "Original Title"

    upd_res = client.post(
        "/api/folders/tags",
        json={
            "rel_path": "Album/Song.wav",
            "title": "Edited Title",
            "artists": ["New Artist", "Feat Guest"],
            "album": "Edited Album",
            "album_artist": "New Artist",
            "year": 2026,
            "track_number": 2,
            "genre": "",
            "label": "Test Label",
            "isrc": "",
        },
    )
    assert upd_res.status_code == 200
    updated = read_embedded_tags(wav_path)
    assert updated.title == "Edited Title"
    assert updated.artists == ["New Artist", "Feat Guest"]
    assert updated.album == "Edited Album"
    assert updated.album_artist == "New Artist"
    assert updated.year == 2026
    assert updated.track_number == 2
    assert updated.genre == ""
    assert updated.label == "Test Label"
    assert updated.isrc is None
    # Existing cover & lyrics preserved!
    assert read_embedded_cover(wav_path) is not None
    assert read_embedded_lyrics(wav_path) == "[00:01.00] Keep these lyrics intact"

    # Also verify direct helper rejects missing file
    with pytest.raises(FileNotFoundError):
        update_library_track_tags(lib, UpdateFileTagsRequest(rel_path="Album/Missing.wav", title="A"))


def test_convert_library_tracks_real_ffmpeg(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from needledrop.downloader import (
        read_embedded_cover,
        read_embedded_lyrics,
        read_embedded_tags,
        resolve_ffmpeg_path,
    )

    ffmpeg_path, _ = resolve_ffmpeg_path()
    assert ffmpeg_path is not None

    lib = tmp_path / "lib"
    src_wav = _create_tagged_wav(
        lib / "Master" / "Demo.wav",
        title="Studio Master",
        artists=["Harborline"],
        album="Tape One",
        genre="Ambient",
        year=2026,
        lrc="[00:02.00] Hello world",
    )
    png = _make_png_bytes()
    embed_metadata(
        src_wav,
        TrackMetadata(
            id="demo",
            title="Studio Master",
            artists=["Harborline"],
            album="Tape One",
            genre="Ambient",
            year=2026,
        ),
        cover_bytes=png,
        lyrics="[00:02.00] Hello world",
    )

    monkeypatch.setattr(download_manager, "base_dir", lib)
    monkeypatch.setattr("needledrop.downloader.HISTORY_FILE", tmp_path / "history.json")
    client = TestClient(app)

    # Convert WAV -> FLAC keeping original
    r_flac = client.post(
        "/api/folders/convert",
        json={"source_paths": ["Master/Demo.wav"], "target_format": "flac", "keep_originals": True},
    )
    assert r_flac.status_code == 200
    data = r_flac.json()
    assert data["converted"] == 1
    assert data["failed"] == 0
    flac_rel = data["output_paths"][0]
    flac_path = lib / flac_rel
    assert src_wav.exists()
    assert flac_path.exists()
    assert flac_path.with_suffix(".lrc").exists()
    tags = read_embedded_tags(flac_path)
    assert tags.title == "Studio Master"
    assert tags.genre == "Ambient"
    assert read_embedded_cover(flac_path) is not None
    assert read_embedded_lyrics(flac_path) == "[00:02.00] Hello world"

    # Same-format conversion without normalize skips cleanly
    r_skip = client.post(
        "/api/folders/convert",
        json={"source_paths": [flac_rel], "target_format": "flac", "keep_originals": True},
    )
    assert r_skip.status_code == 200
    assert r_skip.json()["skipped"] == 1
    assert r_skip.json()["converted"] == 0

    # Convert FLAC -> MP3 replacing original and updating history
    clear_history()
    append_history(
        HistoryEntry(
            id="hist-1",
            title="Studio Master",
            artists=["Harborline"],
            format=AudioFormat.flac,
            file_path=str(flac_path),
            output_filename=flac_path.name,
        )
    )
    r_mp3 = client.post(
        "/api/folders/convert",
        json={"source_paths": [flac_rel], "target_format": "mp3", "bitrate": "192k", "keep_originals": False},
    )
    assert r_mp3.status_code == 200
    assert r_mp3.json()["converted"] == 1
    mp3_path = lib / r_mp3.json()["output_paths"][0]
    assert not flac_path.exists()
    assert mp3_path.exists()
    mp3_tags = read_embedded_tags(mp3_path)
    assert mp3_tags.title == "Studio Master"
    assert read_embedded_cover(mp3_path) is not None
    assert load_history()[0].file_path == str(mp3_path)

    # Convert MP3 -> OPUS into explicit output subfolder
    r_opus = client.post(
        "/api/folders/convert",
        json={
            "source_paths": [r_mp3.json()["output_paths"][0]],
            "target_format": "opus",
            "bitrate": "128k",
            "keep_originals": True,
            "output_folder": "Portable",
        },
    )
    assert r_opus.status_code == 200
    assert r_opus.json()["converted"] == 1
    assert (lib / "Portable" / "Demo.opus").exists()


def test_rename_delete_empty_and_export_m3u8(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from needledrop.library import load_folder_rules, rename_library_folder

    lib = tmp_path / "lib"
    rules_file = tmp_path / "rules.json"
    wav_path = _create_tagged_wav(
        lib / "Chill Mix" / "Calm.wav",
        title="Calm Waves",
        artists=["Sora Vale"],
        album="Night",
        genre="Ambient",
    )
    empty_dir = lib / "Empty Box"
    empty_dir.mkdir(parents=True)

    monkeypatch.setattr(download_manager, "base_dir", lib)
    monkeypatch.setattr("needledrop.library.FOLDER_RULES_FILE", rules_file)
    monkeypatch.setattr("needledrop.downloader.HISTORY_FILE", tmp_path / "history.json")
    clear_history()
    append_history(
        HistoryEntry(
            id="h-rn",
            title="Calm Waves",
            artists=["Sora Vale"],
            format=AudioFormat.wav,
            file_path=str(wav_path),
            output_filename=wav_path.name,
        )
    )

    # Attach a rule to Chill Mix
    create_folder_and_populate(
        lib,
        CreateFolderRequest(
            name="Chill Mix",
            action="copy",
            auto_apply=True,
            apply_to_existing=False,
            genres=["Ambient"],
        ),
        rules_file=rules_file,
    )

    client = TestClient(app)

    # Export M3U8
    m3u_res = client.get("/api/folders/playlist.m3u8", params={"folder": "Chill Mix"})
    assert m3u_res.status_code == 200
    assert "#EXTM3U" in m3u_res.text
    assert "Sora Vale - Calm Waves" in m3u_res.text
    assert "Chill Mix/Calm.wav" in m3u_res.text

    # Rename folder via API (and check rule + history updated)
    rn_res = client.post(
        "/api/folders/rename",
        json={"folder": "Chill Mix", "new_name": "Late Night"},
    )
    assert rn_res.status_code == 200
    assert rn_res.json()["folder"] == "Late Night"
    assert (lib / "Late Night" / "Calm.wav").exists()
    assert not (lib / "Chill Mix").exists()
    assert load_folder_rules(rules_file)[0].relative_path == "Late Night"
    assert load_history()[0].file_path == str(lib / "Late Night" / "Calm.wav")

    # Traversal rejected
    with pytest.raises(ValueError):
        rename_library_folder(lib, "Late Night", "../escape", rules_file=rules_file)

    # Cannot delete root or non-empty folder
    assert client.post("/api/folders/delete-folder", json={"folder": ""}).status_code in {400, 422}
    assert client.post("/api/folders/delete-folder", json={"folder": "."}).status_code == 400
    assert client.post("/api/folders/delete-folder", json={"folder": "Late Night"}).status_code == 400

    # Can delete empty folder
    del_empty = client.post("/api/folders/delete-folder", json={"folder": "Empty Box"})
    assert del_empty.status_code == 200
    assert del_empty.json()["deleted"] is True
    assert not empty_dir.exists()


def test_tag_scan_cache_and_duration_invalidation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import time

    from needledrop.library import _TAG_SCAN_CACHE, _TAG_SCAN_CACHE_LOCK, scan_library
    from needledrop.models import UpdateFileTagsRequest
    from needledrop.library import update_library_track_tags

    lib = tmp_path / "cache_lib"
    rules_file = tmp_path / "rules.json"
    wav_path = _create_tagged_wav(
        lib / "Artist" / "Cached Song.wav",
        title="Original",
        artists=["Artist"],
        album="Album",
        genre="Synth",
    )

    with _TAG_SCAN_CACHE_LOCK:
        _TAG_SCAN_CACHE.clear()

    calls = 0
    real_read = __import__("needledrop.downloader", fromlist=["read_embedded_tags"]).read_embedded_tags

    def _counting_read(path: Path):
        nonlocal calls
        calls += 1
        return real_read(path)

    monkeypatch.setattr("needledrop.library.read_embedded_tags", _counting_read)

    first = scan_library(lib, rules_file)
    assert calls == 1
    assert len(first.tracks) == 1
    assert first.tracks[0].title == "Original"
    assert first.tracks[0].duration_sec is not None and first.tracks[0].duration_sec > 0

    second = scan_library(lib, rules_file)
    assert calls == 1  # Cache hit avoids re-reading Mutagen tags
    assert second.tracks[0].title == "Original"

    # Mutate file tags so mtime/size changes -> cache invalidates automatically
    time.sleep(0.02)
    update_library_track_tags(
        lib,
        UpdateFileTagsRequest(
            rel_path="Artist/Cached Song.wav",
            title="Updated Title",
            artists=["Artist"],
            album="Album",
            genre="Ambient",
        ),
    )
    calls = 0
    third = scan_library(lib, rules_file)
    assert calls == 1
    assert third.tracks[0].title == "Updated Title"


