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
    append_history,
    clear_history,
    detect_source,
    embed_metadata,
    render_output_stem,
    resolve_ffmpeg_path,
    sanitize_filename,
)
from needledrop.models import AudioFormat, HistoryEntry, SourceType, TrackMetadata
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
        "download_dir": str(tmp_path / "music"),
        "setup_completed": True,
    }
    settings_post = client.post("/api/settings", json=new_settings)
    assert settings_post.status_code == 200
    assert settings_post.json() == new_settings

    # History endpoints
    clear_history()
    assert client.get("/api/history").json() == []
    append_history(
        HistoryEntry(
            id="hist-1",
            title="Analog Horizons",
            artists=["Harborline"],
            album="Midnight Tape",
            format=AudioFormat.flac,
            file_path="",
            output_filename="Harborline - Analog Horizons.flac",
            file_size_bytes=28_000_000,
        )
    )
    items = client.get("/api/history").json()
    assert len(items) == 1
    assert items[0]["id"] == "hist-1"
    assert client.delete("/api/history/hist-1").status_code == 200
    assert client.get("/api/history").json() == []

    # App icon endpoint
    assert client.get("/icon.png").status_code == 200
    assert client.get("/favicon.ico").status_code == 200

    missing_job = client.get("/api/jobs/does-not-exist")
    assert missing_job.status_code == 404
