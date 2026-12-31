"""Offline tests for Stem Studio (engine detection, FFmpeg Fast DSP split, projects, mix export, audio security)."""

from __future__ import annotations

import math
import struct
import time
import wave
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from needledrop.downloader import embed_metadata
from needledrop.models import TrackMetadata
from needledrop.server import app, download_manager, stem_manager


def _create_stereo_wav(path: Path, duration_sec: float = 0.8, sample_rate: int = 44100) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    num_frames = int(sample_rate * duration_sec)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        frames = bytearray()
        for i in range(num_frames):
            t = i / sample_rate
            left = int(12000 * (0.6 * math.sin(2 * math.pi * 440 * t) + 0.4 * math.sin(2 * math.pi * 110 * t)))
            right = int(12000 * (0.6 * math.sin(2 * math.pi * 440 * t) - 0.3 * math.sin(2 * math.pi * 880 * t)))
            frames.extend(struct.pack("<hh", left, right))
        wf.writeframes(bytes(frames))
    embed_metadata(
        path,
        TrackMetadata(
            id="stem-test",
            title="Neon Test Track",
            artists=["Test Artist"],
            album="Studio EP",
            genre="Electronic",
        ),
    )
    return path


def _wait_for_job(client: TestClient, job_id: str, timeout_sec: float = 20.0) -> dict:
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        res = client.get(f"/api/stems/jobs/{job_id}")
        assert res.status_code == 200
        data = res.json()
        if data["status"] in {"completed", "error"}:
            return data
        time.sleep(0.15)
    raise AssertionError(f"Stem job {job_id} did not finish within {timeout_sec}s")


def test_stems_engine_status_and_validation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    lib = tmp_path / "stems_lib"
    lib.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(download_manager, "base_dir", lib)

    client = TestClient(app)

    status = client.get("/api/stems/engine")
    assert status.status_code == 200
    body = status.json()
    assert body["fast_dsp_available"] is True
    assert body["ai_engine_download_gb"] == 2.0
    assert body["accelerator"] in {"cuda", "mps", "cpu"}
    assert "htdemucs" in body["models"]
    assert "htdemucs_6s" in body["models"]

    # Reject empty payload, missing file, and traversal
    assert client.post("/api/stems/separate", json={}).status_code == 400
    assert client.post("/api/stems/separate", json={"rel_path": "nope.wav"}).status_code == 404
    assert client.post("/api/stems/separate", json={"rel_path": "../escape.wav"}).status_code == 400
    assert client.get("/api/stems/jobs/does-not-exist").status_code == 404
    assert client.get("/api/stems/audio", params={"path": "../secret.wav"}).status_code == 400


def test_stems_fast_dsp_4_and_6_split_export_and_delete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lib = tmp_path / "stems_lib"
    _create_stereo_wav(lib / "Test Artist" / "Neon Test Track.wav")
    monkeypatch.setattr(download_manager, "base_dir", lib)
    monkeypatch.setattr("needledrop.stems.find_demucs_python", lambda: None)

    client = TestClient(app)

    # 1. 4-stem Fast DSP separation
    j4 = client.post(
        "/api/stems/separate",
        json={
            "rel_path": "Test Artist/Neon Test Track.wav",
            "engine": "fast_dsp",
            "stem_count": 4,
            "output_format": "wav",
        },
    )
    assert j4.status_code == 200
    res4 = _wait_for_job(client, j4.json()["job_id"])
    assert res4["status"] == "completed", res4.get("error")
    proj4 = res4["project"]
    assert proj4["engine_used"] == "fast_dsp"
    assert proj4["stem_count"] == 4
    names4 = [s["name"] for s in proj4["stems"]]
    assert names4 == ["vocals", "drums", "bass", "other"]

    # Audio route streams valid stem bytes
    vocal_rel = next(s["rel_path"] for s in proj4["stems"] if s["name"] == "vocals")
    audio_res = client.get("/api/stems/audio", params={"path": vocal_rel})
    assert audio_res.status_code == 200
    assert len(audio_res.content) > 1000

    # Karaoke WAV export
    exp_wav = client.post(
        "/api/stems/export",
        json={
            "project_id": proj4["id"],
            "gains": {"vocals": 0.0, "drums": 1.0, "bass": 1.0, "other": 1.0},
            "preset_name": "Karaoke",
            "output_format": "wav",
        },
    )
    assert exp_wav.status_code == 200
    exp_wav_body = exp_wav.json()
    assert exp_wav_body["filename"].endswith(".wav")
    assert exp_wav_body["file_size_bytes"] > 1000
    assert (lib / exp_wav_body["rel_path"]).exists()

    # Reject all-muted export
    assert (
        client.post(
            "/api/stems/export",
            json={
                "project_id": proj4["id"],
                "gains": {"vocals": 0.0, "drums": 0.0, "bass": 0.0, "other": 0.0},
                "output_format": "wav",
            },
        ).status_code
        == 400
    )

    # 2. 6-stem Fast DSP separation + Acapella MP3 export
    j6 = client.post(
        "/api/stems/separate",
        json={
            "rel_path": "Test Artist/Neon Test Track.wav",
            "engine": "auto",
            "stem_count": 6,
            "output_format": "wav",
        },
    )
    assert j6.status_code == 200
    res6 = _wait_for_job(client, j6.json()["job_id"])
    assert res6["status"] == "completed", res6.get("error")
    proj6 = res6["project"]
    assert proj6["stem_count"] == 6
    assert [s["name"] for s in proj6["stems"]] == [
        "vocals",
        "drums",
        "bass",
        "guitar",
        "piano",
        "other",
    ]

    exp_mp3 = client.post(
        "/api/stems/export",
        json={
            "project_id": proj6["id"],
            "gains": {"vocals": 1.2, "drums": 0.0, "bass": 0.0, "guitar": 0.0, "piano": 0.0, "other": 0.0},
            "preset_name": "Acapella",
            "output_format": "mp3",
        },
    )
    assert exp_mp3.status_code == 200
    assert exp_mp3.json()["filename"].endswith(".mp3")
    assert exp_mp3.json()["file_size_bytes"] > 500

    # 3. Projects listing & deletion
    listing = client.get("/api/stems/projects")
    assert listing.status_code == 200
    ids = {p["id"] for p in listing.json()}
    assert proj4["id"] in ids and proj6["id"] in ids

    del_res = client.delete(f"/api/stems/projects/{proj4['id']}")
    assert del_res.status_code == 200
    assert del_res.json()["deleted"] is True
    assert client.delete(f"/api/stems/projects/{proj4['id']}").status_code == 404

    remaining = stem_manager.list_projects(lib)
    assert [p.id for p in remaining] == [proj6["id"]]
