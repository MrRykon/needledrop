"""Unit and API tests for NeedleDrop."""

from __future__ import annotations

import struct
import wave
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from mutagen.wave import WAVE

from needledrop.downloader import (
    detect_source,
    embed_metadata,
    render_output_stem,
    sanitize_filename,
)
from needledrop.models import SourceType, TrackMetadata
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
    # Invalid placeholder gracefully falls back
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

    # Minimal valid PNG signature bytes for cover test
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


def test_api_endpoints(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("needledrop.server.SETTINGS_FILE", tmp_path / "settings.json")
    client = TestClient(app)

    index_res = client.get("/")
    assert index_res.status_code == 200
    assert "NeedleDrop" in index_res.text

    health_res = client.get("/api/health")
    assert health_res.status_code == 200
    data = health_res.json()
    assert data["status"] == "ok"
    assert "version" in data
    assert "ffmpeg_available" in data
    assert "yt_dlp_available" in data

    empty_inspect = client.post("/api/inspect", json={"url": "   "})
    assert empty_inspect.status_code == 400

    settings_get = client.get("/api/settings")
    assert settings_get.status_code == 200
    assert settings_get.json()["default_format"] in {"flac", "wav", "opus", "m4a", "mp3"}

    new_settings = {
        "default_format": "opus",
        "bitrate": "256k",
        "embed_cover": True,
        "embed_lyrics": False,
        "output_template": "{track_number} - {title}",
    }
    settings_post = client.post("/api/settings", json=new_settings)
    assert settings_post.status_code == 200
    assert settings_post.json() == new_settings

    missing_job = client.get("/api/jobs/does-not-exist")
    assert missing_job.status_code == 404
