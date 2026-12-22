"""Unit and API tests for NeedleDrop desktop app, bundled FFmpeg, tagging, and API."""

from __future__ import annotations

import struct
import wave
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from mutagen.wave import WAVE

from needledrop.desktop import DesktopBridge
from needledrop.downloader import (
    DownloadManager,
    append_history,
    clear_history,
    detect_source,
    embed_metadata,
    read_embedded_tags,
    render_output_stem,
    resolve_ffmpeg_path,
    resolve_track_dir,
    sanitize_filename,
)
from needledrop.models import (
    AudioFormat,
    DownloadRequest,
    FolderStructure,
    HistoryEntry,
    SourceType,
    TrackMetadata,
)
from needledrop.server import app


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("https://open.spotify.com/track/4cOdK2wGLETKBW3PvgPWqT", SourceType.spotify_track),
        ("https://open.spotify.com/intl-es/track/4cOdK2wGLETKBW3PvgPWqT?si=abc", SourceType.spotify_track),
        ("https://open.spotify.com/album/1ATL5GLyefJaxhQzSPVrLX", SourceType.spotify_album),
        ("https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M", SourceType.spotify_playlist),
        ("https://open.spotify.com/artist/4Z8W4fKeB5YxbusRsdQVPb", SourceType.spotify_artist),
        ("spotify:track:4cOdK2wGLETKBW3PvgPWqT", SourceType.spotify_track),
        ("spotify:playlist:37i9dQZF1DXcBWIGoYBM5M", SourceType.spotify_playlist),
        ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", SourceType.youtube_video),
        ("https://youtu.be/dQw4w9WgXcQ", SourceType.youtube_video),
        ("https://music.youtube.com/watch?v=dQw4w9WgXcQ&list=RDAMVM", SourceType.youtube_video),
        ("https://www.youtube.com/shorts/abc123XYZ", SourceType.youtube_video),
        ("https://www.youtube.com/playlist?list=PL1234567890", SourceType.youtube_playlist),
        ("https://music.youtube.com/playlist?list=OLAK5uy_test", SourceType.youtube_playlist),
        ("Harborline Analog Horizons", SourceType.search),
        ("   ", SourceType.search),
    ],
)
def test_detect_source(query: str, expected: SourceType) -> None:
    assert detect_source(query) == expected


def test_resolve_ffmpeg_bundled_or_system() -> None:
    path, source = resolve_ffmpeg_path()
    assert path is not None
    assert Path(path).exists()
    assert source in {"system", "bundled"}


def test_sanitize_and_render_output_stem() -> None:
    assert sanitize_filename('Artist: "Song" / Live?') == "Artist_ _Song_ _ Live_"
    meta = TrackMetadata(
        id="t1",
        title="Analog Horizons",
        artists=["Harborline", "Sora Vale"],
        album="Midnight Tape",
        year=2026,
        track_number=2,
    )
    assert (
        render_output_stem("{track_number} - {artists} - {title}", meta)
        == "02 - Harborline, Sora Vale - Analog Horizons"
    )
    assert render_output_stem("{nonexistent}", meta) == "Harborline, Sora Vale - Analog Horizons"


def _create_tiny_wav(path: Path) -> None:
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(8000)
        wf.writeframes(struct.pack("<" + "h" * 800, *([0] * 800)))


def test_embed_metadata_wav_id3(tmp_path: Path) -> None:
    wav_file = tmp_path / "sample.wav"
    _create_tiny_wav(wav_file)

    png_bytes = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDRfake"
    meta = TrackMetadata(
        id="t1",
        title="Analog Horizons",
        artists=["Harborline"],
        album="Midnight Tape",
        year=2026,
        track_number=1,
        genre="Downtempo",
        isrc="USND26000101",
    )
    embed_metadata(wav_file, meta, cover_bytes=png_bytes, lyrics="[00:01.00] Drift into night")

    tagged = WAVE(str(wav_file))
    assert tagged.tags is not None
    assert str(tagged.tags["TIT2"]) == "Analog Horizons"
    assert str(tagged.tags["TPE1"]) == "Harborline"
    assert str(tagged.tags["TALB"]) == "Midnight Tape"
    assert str(tagged.tags["TDRC"]) == "2026"
    assert str(tagged.tags["TRCK"]) == "1"
    assert str(tagged.tags["TCON"]) == "Downtempo"
    assert str(tagged.tags["TSRC"]) == "USND26000101"
    assert any(k.startswith("USLT") for k in tagged.tags.keys())
    assert any(k.startswith("APIC") for k in tagged.tags.keys())


def test_desktop_bridge_info() -> None:
    bridge = DesktopBridge()
    info = bridge.get_app_info()
    assert info["desktop"] is True
    assert "version" in info
    assert "platform" in info


def test_api_endpoints(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("needledrop.server.SETTINGS_FILE", tmp_path / "settings.json")
    monkeypatch.setattr("needledrop.downloader.HISTORY_FILE", tmp_path / "history.json")
    client = TestClient(app)

    index_res = client.get("/")
    assert index_res.status_code == 200
    assert "NeedleDrop" in index_res.text

    health_res = client.get("/api/health")
    assert health_res.status_code == 200
    data = health_res.json()
    assert data["status"] == "ok"
    assert data["ffmpeg_available"] is True
    assert data["ffmpeg_source"] in {"system", "bundled"}
    assert data["mutagen_available"] is True
    assert data["yt_dlp_available"] is True

    empty_inspect = client.post("/api/inspect", json={"url": "   "})
    assert empty_inspect.status_code == 400

    empty_batch = client.post("/api/inspect/batch", json={"urls": ["  ", ""]})
    assert empty_batch.status_code == 400

    new_settings = {
        "default_format": "opus",
        "bitrate": "256k",
        "embed_cover": True,
        "embed_lyrics": False,
        "save_lrc_file": True,
        "output_template": "{track_number} - {title}",
        "folder_structure": "artist_album",
        "concurrent_downloads": 4,
        "skip_existing": False,
        "normalize_audio": True,
        "download_dir": str(tmp_path / "music"),
        "setup_completed": True,
        "enrich_musicbrainz": False,
    }
    settings_post = client.post("/api/settings", json=new_settings)
    assert settings_post.status_code == 200
    assert settings_post.json() == new_settings

    # History endpoints + tags inspection
    wav_file = tmp_path / "tagged_sample.wav"
    _create_tiny_wav(wav_file)
    embed_metadata(
        wav_file,
        TrackMetadata(
            id="t-api",
            title="Analog Horizons",
            artists=["Harborline"],
            album="Midnight Tape",
            year=2026,
            track_number=1,
            genre="Downtempo",
            isrc="USND26000101",
        ),
        cover_bytes=b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDRfake",
        lyrics="[00:01.00] Drift into night",
    )

    clear_history()
    assert client.get("/api/history").json() == []
    append_history(
        HistoryEntry(
            id="hist-1",
            title="Analog Horizons",
            artists=["Harborline"],
            album="Midnight Tape",
            format=AudioFormat.wav,
            file_path=str(wav_file),
            output_filename="Harborline - Analog Horizons.wav",
            file_size_bytes=wav_file.stat().st_size,
        )
    )
    items = client.get("/api/history").json()
    assert len(items) == 1
    assert items[0]["id"] == "hist-1"

    tags_res = client.get("/api/history/hist-1/tags")
    assert tags_res.status_code == 200
    tags_data = tags_res.json()
    assert tags_data["title"] == "Analog Horizons"
    assert tags_data["artists"] == ["Harborline"]
    assert tags_data["has_cover"] is True
    assert tags_data["has_lyrics"] is True
    assert tags_data["format"] == "wav"
    assert tags_data["sample_rate"] == 8000
    assert client.get("/api/history/missing-id/tags").status_code == 404

    assert client.delete("/api/history/hist-1").status_code == 200
    assert client.get("/api/history").json() == []

    # App icon endpoint
    assert client.get("/icon.png").status_code == 200
    assert client.get("/favicon.ico").status_code == 200

    missing_job = client.get("/api/jobs/does-not-exist")
    assert missing_job.status_code == 404
    assert client.post("/api/jobs/does-not-exist/cancel").status_code == 404
    assert client.post("/api/jobs/does-not-exist/retry").status_code == 404


def test_resolve_track_dir(tmp_path: Path) -> None:
    meta = TrackMetadata(
        id="t1",
        title="Analog Horizons",
        artists=["Harborline", "Sora Vale"],
        album="Midnight Tape",
    )
    assert resolve_track_dir(tmp_path, FolderStructure.flat, meta) == tmp_path
    assert resolve_track_dir(tmp_path, FolderStructure.artist, meta) == tmp_path / "Harborline"
    assert resolve_track_dir(tmp_path, FolderStructure.album, meta) == tmp_path / "Midnight Tape"
    assert (
        resolve_track_dir(tmp_path, FolderStructure.artist_album, meta)
        == tmp_path / "Harborline" / "Midnight Tape"
    )


def test_read_embedded_tags_wav(tmp_path: Path) -> None:
    wav_file = tmp_path / "sample.wav"
    _create_tiny_wav(wav_file)
    meta = TrackMetadata(
        id="t1",
        title="Amber Static",
        artists=["Harborline", "Sora Vale"],
        album="Midnight Tape",
        year=2026,
        track_number=2,
        genre="Downtempo",
        isrc="USND26000102",
    )
    embed_metadata(
        wav_file,
        meta,
        cover_bytes=b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDRfake",
        lyrics="[00:05.00] Tape hiss fades away",
    )
    parsed = read_embedded_tags(wav_file)
    assert parsed.title == "Amber Static"
    assert parsed.artists == ["Harborline", "Sora Vale"]
    assert parsed.album == "Midnight Tape"
    assert parsed.year == 2026
    assert parsed.track_number == 2
    assert parsed.genre == "Downtempo"
    assert parsed.isrc == "USND26000102"
    assert parsed.has_cover is True
    assert parsed.has_lyrics is True
    assert parsed.lyrics_preview is not None
    assert "Tape hiss" in parsed.lyrics_preview
    assert parsed.format == "wav"
    assert parsed.sample_rate == 8000
    assert parsed.channels == 1
    assert parsed.file_size_bytes == wav_file.stat().st_size

    with pytest.raises(FileNotFoundError):
        read_embedded_tags(tmp_path / "nope.wav")


def test_download_manager_skip_existing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    mgr = DownloadManager(base_dir=tmp_path)
    meta = TrackMetadata(
        id="t1",
        title="Analog Horizons",
        artists=["Harborline"],
        album="Midnight Tape",
    )
    target_dir = resolve_track_dir(tmp_path, FolderStructure.artist_album, meta)
    existing = target_dir / "Harborline - Analog Horizons.wav"
    _create_tiny_wav(existing)

    called = False

    def _fail_download(*args, **kwargs):  # type: ignore[no-untyped-def]
        nonlocal called
        called = True
        raise AssertionError("Should have skipped existing file")

    monkeypatch.setattr(mgr, "_download_single_track", _fail_download)
    monkeypatch.setattr(
        "needledrop.downloader.ensure_deno_runtime", lambda auto_download=True: {}
    )
    req = DownloadRequest(
        tracks=[meta],
        format=AudioFormat.wav,
        folder_structure=FolderStructure.artist_album,
        skip_existing=True,
    )
    mgr._jobs["job-skip"] = mgr._jobs.get("job-skip") or __import__(
        "needledrop.models", fromlist=["JobStatus"]
    ).JobStatus(job_id="job-skip")
    out = mgr._execute_sync("job-skip", req)
    assert out == existing
    assert called is False


def test_spotify_album_inspect_fast_and_string_year(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    from spotdl.types.album import Album
    from spotdl.types.song import Song
    from spotdl.utils.spotify import SpotifyClient

    from needledrop.downloader import ensure_spotify_client, inspect_url

    monkeypatch.setattr(SpotifyClient, "_instance", None)
    monkeypatch.setattr(SpotifyClient, "_use_official_api", False)
    client = ensure_spotify_client()
    assert client is not None
    # Calling again is idempotent and returns the same instance
    assert ensure_spotify_client() is client

    fake_song = SimpleNamespace(
        song_id="tr-1",
        name="Dejarte Ir",
        artists=["Maisak"],
        artist="Maisak",
        album_name="Vallenatico pa la Disco",
        album_artist="Maisak",
        year="2026",
        date="2026-01-10",
        track_number=1,
        tracks_count=17,
        disc_number=1,
        disc_count=1,
        genres=["", "Vallenato", " "],
        publisher="Independent",
        duration=156,
        cover_url="https://i.scdn.co/image/example",
        url="https://open.spotify.com/track/16vfIvWt0Gw8z2Kj3CE3qt",
        isrc="USXX26000001",
        lyrics=None,
    )
    captured: dict[str, object] = {}

    def _fake_album_from_url(url: str, fetch_songs: bool = True):  # type: ignore[no-untyped-def]
        captured["url"] = url
        captured["fetch_songs"] = fetch_songs
        return SimpleNamespace(
            name="Vallenatico pa la Disco",
            songs=[fake_song],
            urls=[fake_song.url],
        )

    def _forbid_song_from_url(*args, **kwargs):  # type: ignore[no-untyped-def]
        raise AssertionError("Should not re-fetch each track with Song.from_url")

    monkeypatch.setattr(Album, "from_url", _fake_album_from_url)
    monkeypatch.setattr(Song, "from_url", _forbid_song_from_url)

    res = inspect_url("https://open.spotify.com/album/2NIdcHU9Bs37j9a7WHtUMH?si=abc")
    assert captured["fetch_songs"] is False
    assert res.source == SourceType.spotify_album
    assert res.collection_title == "Vallenatico pa la Disco"
    assert len(res.tracks) == 1
    track = res.tracks[0]
    assert track.year == 2026
    assert track.album_artist == "Maisak"
    assert track.total_tracks == 17
    assert track.disc_number == 1
    assert track.total_discs == 1
    assert track.genre == "Vallenato"
    assert track.label == "Independent"


def test_spotify_inspect_keyerror_friendly_message(monkeypatch: pytest.MonkeyPatch) -> None:
    from spotdl.types.album import Album
    from spotdl.utils.spotify import SpotifyClient

    from needledrop.downloader import inspect_url

    monkeypatch.setattr(SpotifyClient, "_instance", None)
    monkeypatch.setattr(SpotifyClient, "_use_official_api", False)

    def _raise_keyerror(url: str, fetch_songs: bool = True):  # type: ignore[no-untyped-def]
        raise KeyError("artists")

    monkeypatch.setattr(Album, "from_url", _raise_keyerror)

    with pytest.raises(RuntimeError, match="Spotify did not return metadata"):
        inspect_url("https://open.spotify.com/album/2NldcHU9Bs37j9a7WHtUMH")


def test_download_manager_album_layout_desktop_and_web(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    from needledrop.models import JobStatus

    music_dir = tmp_path / "music"
    cache_dir = tmp_path / "cache"
    monkeypatch.setattr(
        "needledrop.downloader.ensure_deno_runtime", lambda auto_download=True: {}
    )
    monkeypatch.setattr(
        "needledrop.downloader.get_app_paths",
        lambda: SimpleNamespace(cache_dir=cache_dir),
    )

    tracks = [
        TrackMetadata(
            id="t1",
            title="Track One",
            artists=["Artist A"],
            album="Album X",
            track_number=1,
        ),
        TrackMetadata(
            id="t2",
            title="Track Two",
            artists=["Artist A"],
            album="Album X",
            track_number=2,
        ),
    ]
    req = DownloadRequest(
        tracks=tracks,
        format=AudioFormat.wav,
        folder_structure=FolderStructure.artist_album,
        embed_cover=False,
        embed_lyrics=False,
    )

    mgr = DownloadManager(base_dir=music_dir)

    def _fake_download(meta, dest_dir, stem, fmt, bitrate, ffmpeg_path, on_converting, job_id=None):  # type: ignore[no-untyped-def]
        out = dest_dir / f"{stem}.{fmt.value}"
        _create_tiny_wav(out)
        on_converting()
        return out

    monkeypatch.setattr(mgr, "_download_single_track", _fake_download)

    # Desktop mode: clean files in music_dir, no nd_* temp folders, no .zip clutter
    monkeypatch.setenv("NEEDLEDROP_DESKTOP_MODE", "1")
    mgr._jobs["job-desk"] = JobStatus(job_id="job-desk", total_tracks=2)
    out_desk = mgr._execute_sync("job-desk", req)
    assert out_desk.parent == music_dir / "Artist A" / "Album X"
    assert not list(music_dir.glob("nd_*"))
    assert not list(music_dir.rglob("*.zip"))
    assert len(list((music_dir / "Artist A" / "Album X").glob("*.wav"))) == 2
    assert mgr._job_sizes["job-desk"] > out_desk.stat().st_size

    # Web mode: clean files in music_dir + zip bundle placed under cache_dir/bundles
    monkeypatch.delenv("NEEDLEDROP_DESKTOP_MODE", raising=False)
    mgr._jobs["job-web"] = JobStatus(job_id="job-web", total_tracks=2)
    out_web = mgr._execute_sync("job-web", req)
    assert out_web.suffix == ".zip"
    assert out_web.parent == cache_dir / "bundles"
    assert not list(music_dir.glob("nd_*"))
    assert not list(music_dir.rglob("*.zip"))


def test_spotify_download_falls_back_to_ytdlp_search(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import spotdl.download.downloader as spotdl_dl
    import yt_dlp
    from spotdl.utils.spotify import SpotifyClient

    monkeypatch.setattr(SpotifyClient, "_instance", None)
    monkeypatch.setattr(SpotifyClient, "_use_official_api", False)
    monkeypatch.setattr(
        "needledrop.downloader.ensure_deno_runtime", lambda auto_download=True: {}
    )

    class _FailingSpotDownloader:
        def __init__(self, opts):  # type: ignore[no-untyped-def]
            self.opts = opts
            self.loop = None

        def download_song(self, song):  # type: ignore[no-untyped-def]
            raise RuntimeError("simulated spotdl failure")

    captured_targets: list[str] = []

    class _FakeYoutubeDL:
        def __init__(self, opts):  # type: ignore[no-untyped-def]
            self.opts = opts

        def __enter__(self):  # type: ignore[no-untyped-def]
            return self

        def __exit__(self, *args):  # type: ignore[no-untyped-def]
            return False

        def download(self, urls):  # type: ignore[no-untyped-def]
            captured_targets.extend(urls)
            out_file = tmp_path / "Maisak - Dejarte Ir.wav"
            _create_tiny_wav(out_file)

    monkeypatch.setattr(spotdl_dl, "Downloader", _FailingSpotDownloader)
    monkeypatch.setattr(yt_dlp, "YoutubeDL", _FakeYoutubeDL)

    mgr = DownloadManager(base_dir=tmp_path)
    meta = TrackMetadata(
        id="sp-1",
        title="Dejarte Ir",
        artists=["Maisak"],
        album="Vallenatico pa la Disco",
        source=SourceType.spotify_album,
        source_url="https://open.spotify.com/track/16vfIvWt0Gw8z2Kj3CE3qt",
    )
    out = mgr._download_single_track(
        meta=meta,
        dest_dir=tmp_path,
        stem="Maisak - Dejarte Ir",
        fmt=AudioFormat.wav,
        bitrate="auto",
        ffmpeg_path="ffmpeg",
        on_converting=lambda: None,
    )
    assert out.exists()
    assert out.name == "Maisak - Dejarte Ir.wav"
    assert captured_targets == ["ytsearch1:Maisak Dejarte Ir"]


def test_bundled_runtime_data_available_offline() -> None:
    import certifi
    from curl_cffi.requests import Session as CurlSession
    from spotdl.utils.formatter import slugify
    from ytmusicapi import YTMusic

    assert slugify("Mi Flaca, Mi Amor, Mi Bebé") == "mi-flaca-mi-amor-mi-bebe"
    assert slugify("東京ナイト")
    YTMusic()
    assert Path(certifi.where()).is_file()
    session = CurlSession()
    session.close()


def test_resolve_track_dir_collection_folder_and_album_artist(tmp_path: Path) -> None:
    collab_meta = TrackMetadata(
        id="t1",
        title="Distancia",
        artists=["Maisak", "Justin Quiles"],
        album="Vallenatico pa la Disco",
        album_artist="Maisak",
        source=SourceType.spotify_album,
    )
    # album_artist takes precedence over artists[0]
    collab_meta_guest_first = collab_meta.model_copy(
        update={"artists": ["Justin Quiles", "Maisak"]}
    )
    assert (
        resolve_track_dir(tmp_path, FolderStructure.artist_album, collab_meta_guest_first)
        == tmp_path / "Maisak" / "Vallenatico pa la Disco"
    )

    # collection_folder creates album folder even when folder_structure is flat
    assert (
        resolve_track_dir(
            tmp_path,
            FolderStructure.flat,
            collab_meta,
            collection_folder="Vallenatico pa la Disco",
        )
        == tmp_path / "Vallenatico pa la Disco"
    )
    # Does not double-nest under album or artist_album
    assert (
        resolve_track_dir(
            tmp_path,
            FolderStructure.album,
            collab_meta,
            collection_folder="Vallenatico pa la Disco",
        )
        == tmp_path / "Vallenatico pa la Disco"
    )
    assert (
        resolve_track_dir(
            tmp_path,
            FolderStructure.artist_album,
            collab_meta_guest_first,
            collection_folder="Vallenatico pa la Disco",
        )
        == tmp_path / "Maisak" / "Vallenatico pa la Disco"
    )

    # Playlist keeps all tracks together in one folder regardless of artist_album
    playlist_meta = TrackMetadata(
        id="p1",
        title="Song One",
        artists=["Various Artist"],
        album="Some Album",
        source=SourceType.spotify_playlist,
    )
    assert (
        resolve_track_dir(
            tmp_path,
            FolderStructure.artist_album,
            playlist_meta,
            collection_folder="Gym Mix",
        )
        == tmp_path / "Gym Mix"
    )

    # Path traversal characters are sanitized safely inside base_dir
    safe_dir = resolve_track_dir(
        tmp_path,
        FolderStructure.flat,
        collab_meta,
        collection_folder="../evil/name",
    )
    assert safe_dir.parent == tmp_path
    assert ".." not in safe_dir.name or safe_dir.resolve().is_relative_to(tmp_path.resolve())
    assert safe_dir.resolve().is_relative_to(tmp_path.resolve())


def test_download_manager_album_creates_collection_folder_when_flat(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from needledrop.models import JobStatus

    music_dir = tmp_path / "music"
    monkeypatch.setenv("NEEDLEDROP_DESKTOP_MODE", "1")
    monkeypatch.setattr(
        "needledrop.downloader.ensure_deno_runtime", lambda auto_download=True: {}
    )

    tracks = [
        TrackMetadata(
            id="a1",
            title="Dejarte Ir",
            artists=["Maisak"],
            album="Vallenatico pa la Disco",
            album_artist="Maisak",
            track_number=1,
            source=SourceType.spotify_album,
        ),
        TrackMetadata(
            id="a2",
            title="3 Minutos",
            artists=["Maisak"],
            album="Vallenatico pa la Disco",
            album_artist="Maisak",
            track_number=2,
            source=SourceType.spotify_album,
        ),
    ]
    req = DownloadRequest(
        tracks=tracks,
        format=AudioFormat.wav,
        folder_structure=FolderStructure.flat,
        collection_folder="Vallenatico pa la Disco",
        embed_cover=False,
        embed_lyrics=False,
    )

    mgr = DownloadManager(base_dir=music_dir)

    def _fake_download(meta, dest_dir, stem, fmt, bitrate, ffmpeg_path, on_converting, job_id=None):  # type: ignore[no-untyped-def]
        out = dest_dir / f"{stem}.{fmt.value}"
        _create_tiny_wav(out)
        on_converting()
        return out

    monkeypatch.setattr(mgr, "_download_single_track", _fake_download)
    mgr._jobs["job-album"] = JobStatus(job_id="job-album", total_tracks=2)
    out = mgr._execute_sync("job-album", req)
    album_dir = music_dir / "Vallenatico pa la Disco"
    assert out.parent == album_dir
    assert len(list(album_dir.glob("*.wav"))) == 2
    assert not list(music_dir.glob("*.wav"))


def test_download_manager_pause_resume_cancel_and_api(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import threading
    import time

    from needledrop.models import JobStatus
    from needledrop.server import download_manager

    mgr = DownloadManager(base_dir=tmp_path)
    job_id = "job-pr"
    mgr._jobs[job_id] = JobStatus(job_id=job_id, status="fetching", total_tracks=2)
    ev = threading.Event()
    ev.set()
    mgr._pause_events[job_id] = ev

    paused = mgr.pause_job(job_id)
    assert paused is not None and paused.status == "paused"

    # Worker thread blocks while paused, then resumes cleanly
    woke = threading.Event()

    def _worker() -> None:
        mgr._wait_if_paused(job_id)
        woke.set()

    t = threading.Thread(target=_worker)
    t.start()
    time.sleep(0.15)
    assert not woke.is_set()

    resumed = mgr.resume_job(job_id)
    assert resumed is not None and resumed.status == "fetching"
    t.join(timeout=2.0)
    assert woke.is_set()

    # Cancel while paused wakes blocked worker and raises _JobCancelledError
    mgr.pause_job(job_id)
    cancelled_seen = threading.Event()

    def _cancel_worker() -> None:
        from needledrop.downloader import _JobCancelledError

        try:
            mgr._wait_if_paused(job_id)
        except _JobCancelledError:
            cancelled_seen.set()

    t2 = threading.Thread(target=_cancel_worker)
    t2.start()
    time.sleep(0.1)
    cancelled = mgr.cancel_job(job_id)
    assert cancelled is not None and cancelled.status == "cancelled"
    t2.join(timeout=2.0)
    assert cancelled_seen.is_set()

    # Verify REST pause/resume routes
    client = TestClient(app)
    assert client.post("/api/jobs/nonexistent/pause").status_code == 404
    assert client.post("/api/jobs/nonexistent/resume").status_code == 404

    api_job_id = "job-api-pr"
    download_manager._jobs[api_job_id] = JobStatus(job_id=api_job_id, status="fetching", total_tracks=1)
    api_ev = threading.Event()
    api_ev.set()
    download_manager._pause_events[api_job_id] = api_ev
    try:
        r_pause = client.post(f"/api/jobs/{api_job_id}/pause")
        assert r_pause.status_code == 200
        assert r_pause.json()["status"] == "paused"
        r_resume = client.post(f"/api/jobs/{api_job_id}/resume")
        assert r_resume.status_code == 200
        assert r_resume.json()["status"] == "fetching"
    finally:
        download_manager._jobs.pop(api_job_id, None)
        download_manager._pause_events.pop(api_job_id, None)
        download_manager._paused.discard(api_job_id)
        download_manager._pause_prev_status.pop(api_job_id, None)


def test_parallel_album_cover_cache_and_partial_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import requests

    from needledrop.downloader import _COVER_CACHE, _fetch_cover_bytes
    from needledrop.models import JobStatus

    _COVER_CACHE.clear()
    fetch_calls = 0

    class _FakeResp:
        def __enter__(self):  # type: ignore[no-untyped-def]
            return self

        def __exit__(self, *args):  # type: ignore[no-untyped-def]
            return False

        def raise_for_status(self) -> None:
            return None

        def iter_content(self, chunk_size: int = 65536):  # type: ignore[no-untyped-def]
            yield b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDRfake"

    def _fake_get(url: str, timeout: int = 15, stream: bool = True):  # type: ignore[no-untyped-def]
        nonlocal fetch_calls
        fetch_calls += 1
        return _FakeResp()

    monkeypatch.setattr(requests, "get", _fake_get)
    monkeypatch.setattr("needledrop.downloader.is_safe_public_http_url", lambda _u: True)
    monkeypatch.setattr(
        "needledrop.downloader.ensure_deno_runtime", lambda auto_download=True: {}
    )
    monkeypatch.setenv("NEEDLEDROP_DESKTOP_MODE", "1")

    cover_url = "https://example.com/album-cover.png"
    assert _fetch_cover_bytes(cover_url) is not None
    assert _fetch_cover_bytes(cover_url) is not None
    assert _fetch_cover_bytes(cover_url) is not None
    assert fetch_calls == 1

    music_dir = tmp_path / "music"
    mgr = DownloadManager(base_dir=music_dir)

    def _partial_download(
        meta, dest_dir, stem, fmt, bitrate, ffmpeg_path, on_converting, job_id=None
    ):  # type: ignore[no-untyped-def]
        if meta.title == "Broken Track":
            raise RuntimeError("transient upstream failure")
        out = dest_dir / f"{stem}.{fmt.value}"
        _create_tiny_wav(out)
        on_converting()
        return out

    monkeypatch.setattr(mgr, "_download_single_track", _partial_download)
    tracks = [
        TrackMetadata(id="t1", title="Good 1", artists=["A"], album="Alb", cover_url=cover_url),
        TrackMetadata(id="t2", title="Broken Track", artists=["A"], album="Alb", cover_url=cover_url),
        TrackMetadata(id="t3", title="Good 2", artists=["A"], album="Alb", cover_url=cover_url),
    ]
    req = DownloadRequest(
        tracks=tracks,
        format=AudioFormat.wav,
        folder_structure=FolderStructure.flat,
        collection_folder="Alb",
        concurrent_downloads=3,
        embed_cover=True,
        embed_lyrics=False,
    )
    mgr._jobs["job-par"] = JobStatus(job_id="job-par", total_tracks=3)
    out = mgr._execute_sync("job-par", req)
    assert out.parent == music_dir / "Alb"
    assert mgr._job_dirs["job-par"] == music_dir / "Alb"
    assert mgr._job_failed_counts["job-par"] == 1
    assert len(list((music_dir / "Alb").glob("*.wav"))) == 2
    assert fetch_calls == 1


def test_maintenance_cache_endpoints(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    fake_cache = tmp_path / "cache"
    fake_spotdl_tmp = tmp_path / "spotdl_tmp"
    (fake_cache / "bundles").mkdir(parents=True)
    fake_spotdl_tmp.mkdir(parents=True)
    (fake_cache / "bundles" / "old.zip").write_bytes(b"1234567890")
    (fake_spotdl_tmp / "scratch.webm").write_bytes(b"abcdef")
    # Library file must NEVER be touched
    music_file = tmp_path / "keep.flac"
    music_file.write_bytes(b"music-bytes")

    monkeypatch.setattr(
        "needledrop.downloader.get_app_paths",
        lambda: SimpleNamespace(cache_dir=fake_cache),
    )
    monkeypatch.setattr("spotdl.utils.config.get_temp_path", lambda: fake_spotdl_tmp)

    client = TestClient(app)
    status = client.get("/api/maintenance/status")
    assert status.status_code == 200
    assert status.json()["cache_files"] == 2
    assert status.json()["cache_bytes"] == 16

    cleaned = client.post("/api/maintenance/clean-cache")
    assert cleaned.status_code == 200
    assert cleaned.json()["removed_files"] == 2
    assert cleaned.json()["freed_bytes"] == 16
    assert cleaned.json()["cache_files"] == 0
    assert music_file.exists()


def test_windows_version_info_parses_as_python_ast() -> None:
    import ast

    vi_path = Path("packaging/windows/version_info.txt")
    assert vi_path.exists()
    text = vi_path.read_text(encoding="utf-8")
    tree = ast.parse(text, filename=str(vi_path))
    assert any(
        isinstance(node, ast.Expr)
        and isinstance(node.value, ast.Call)
        and isinstance(node.value.func, ast.Name)
        and node.value.func.id == "VSVersionInfo"
        for node in tree.body
    )


def test_download_manager_eta_and_retry_failed_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio
    import time

    from needledrop.downloader import DownloadManager
    from needledrop.models import AudioFormat, DownloadRequest, JobStatus, TrackMetadata

    music_dir = tmp_path / "music"
    mgr = DownloadManager(base_dir=music_dir)
    monkeypatch.setattr("needledrop.downloader.resolve_ffmpeg_path", lambda: ("/usr/bin/ffmpeg", "system"))
    monkeypatch.setattr("needledrop.downloader.ensure_deno_runtime", lambda auto_download=True: {})
    monkeypatch.setattr("needledrop.downloader.embed_metadata", lambda *a, **kw: None)
    monkeypatch.setattr("needledrop.downloader._fetch_cover_bytes", lambda url: None)

    def _fake_download(meta, dest_dir, stem, fmt, bitrate, ffmpeg_path, on_converting, job_id=None):
        time.sleep(0.05)
        if meta.id == "t2":
            raise RuntimeError("transient stream failure")
        dest_dir.mkdir(parents=True, exist_ok=True)
        out = dest_dir / f"{stem}.{fmt.value}"
        out.write_bytes(b"RIFFdata")
        return out

    monkeypatch.setattr(mgr, "_download_single_track", _fake_download)

    tracks = [
        TrackMetadata(id="t1", title="One", artists=["Art"], album="Alb", source_url="https://example.com/1"),
        TrackMetadata(id="t2", title="Two", artists=["Art"], album="Alb", source_url="https://example.com/2"),
        TrackMetadata(id="t3", title="Three", artists=["Art"], album="Alb", source_url="https://example.com/3"),
    ]
    req = DownloadRequest(
        tracks=tracks,
        format=AudioFormat.wav,
        concurrent_downloads=1,
        embed_cover=False,
        embed_lyrics=False,
    )
    mgr._requests["job-eta"] = req
    mgr._jobs["job-eta"] = JobStatus(job_id="job-eta", total_tracks=3)
    observed_etas: list[int] = []
    orig_update = mgr._update

    def _spy_update(job_id: str, **kwargs):
        if kwargs.get("eta_seconds") is not None:
            observed_etas.append(kwargs["eta_seconds"])
        orig_update(job_id, **kwargs)

    monkeypatch.setattr(mgr, "_update", _spy_update)
    mgr._execute_sync("job-eta", req)

    assert len(observed_etas) >= 1
    assert all(e >= 1 for e in observed_etas)
    assert [t.id for t in mgr._job_failed_tracks["job-eta"]] == ["t2"]

    # Verify retry_job(failed_only=True) re-enqueues only failed track t2
    enqueued_reqs: list[DownloadRequest] = []

    def _fake_enqueue(r: DownloadRequest) -> JobStatus:
        enqueued_reqs.append(r)
        return JobStatus(job_id="job-retry-2", total_tracks=len(r.tracks))

    monkeypatch.setattr(mgr, "enqueue", _fake_enqueue)
    retried = mgr.retry_job("job-eta", failed_only=True)
    assert retried is not None
    assert len(enqueued_reqs) == 1
    assert [t.id for t in enqueued_reqs[0].tracks] == ["t2"]

    # Verify REST route passes failed_only query param
    from needledrop import server

    monkeypatch.setattr(server.download_manager, "retry_job", lambda jid, failed_only=False: (
        JobStatus(job_id=f"{jid}-{failed_only}", total_tracks=1)
    ))
    client = TestClient(app)
    resp = client.post("/api/jobs/job-eta/retry?failed_only=true")
    assert resp.status_code == 200
    assert resp.json()["job_id"] == "job-eta-True"
    assert asyncio.iscoroutinefunction(server.retry_job_endpoint)

