"""Offline unit and API tests for security hardening and MusicBrainz Picard metadata."""

from __future__ import annotations

import json
import struct
import wave
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from mutagen.wave import WAVE

from needledrop.__main__ import run_cli
from needledrop.downloader import embed_metadata, is_safe_public_http_url, read_embedded_tags
from needledrop.metadata.picard import PicardMetadataEnricher, open_in_picard
from needledrop.models import (
    AudioFormat,
    EnrichMetadataResponse,
    ExitCode,
    ProviderMode,
    SourceType,
    TrackMetadata,
)
from needledrop.providers.amazon_music import AmazonMusicAdapter
from needledrop.providers.apple_music import AppleMusicAdapter
from needledrop.providers.base import ProviderDependencyError, ProviderError
from needledrop.providers.multi_provider import MultiProviderAdapter
from needledrop.server import app


def _create_tiny_wav(path: Path) -> None:
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(8000)
        wf.writeframes(struct.pack("<" + "h" * 800, *([0] * 800)))


class _FakeResponse:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict[str, Any]:
        return self._payload


class _FakeSecrets:
    def __init__(self, values: dict[tuple[str, str], str] | None = None) -> None:
        self._values = values or {}

    def get(self, provider: str, key: str, default: str | None = None) -> str | None:
        return self._values.get((provider, key), default)


def test_loopback_cors_only() -> None:
    client = TestClient(app)

    for allowed_origin in ("http://127.0.0.1:8000", "http://localhost:8000"):
        res = client.get("/api/health", headers={"Origin": allowed_origin})
        assert res.status_code == 200
        assert res.headers.get("access-control-allow-origin") == allowed_origin

    evil_res = client.get("/api/health", headers={"Origin": "https://evil.example.com"})
    assert evil_res.status_code == 200
    assert "access-control-allow-origin" not in evil_res.headers


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("http://127.0.0.1/secret", False),
        ("http://169.254.169.254/latest/meta-data", False),
        ("http://10.0.0.1/x", False),
        ("http://localhost:8000/", False),
        ("file:///etc/passwd", False),
        ("ftp://example.com/a.jpg", False),
        ("https://coverartarchive.org/release/abc/front-500", True),
    ],
)
def test_is_safe_public_http_url(url: str, expected: bool) -> None:
    assert is_safe_public_http_url(url) is expected


def test_argument_injection_guards(tmp_path: Path) -> None:
    called = False

    def _forbid_run(*args: Any, **kwargs: Any) -> Any:
        nonlocal called
        called = True
        raise AssertionError("Subprocess runner must not be called for unsafe target")

    unsafe_track = TrackMetadata(
        id="inj-1",
        title="Unsafe",
        artists=["Tester"],
        source=SourceType.apple_music_track,
        source_url="--exec=id",
    )

    apple = AppleMusicAdapter(
        secrets=_FakeSecrets({("apple_music", "cookies_path"): "/tmp/cookies.txt"}),  # type: ignore[arg-type]
        runner=_forbid_run,
        which_fn=lambda name: "/usr/bin/gamdl" if name == "gamdl" else None,
    )
    with pytest.raises(ProviderError, match="starting with '-'"):
        apple.download_track(
            unsafe_track, tmp_path, "safe_stem", AudioFormat.flac, mode=ProviderMode.external_cli
        )

    amazon = AmazonMusicAdapter(
        secrets=_FakeSecrets(),  # type: ignore[arg-type]
        runner=_forbid_run,
        which_fn=lambda name: "/usr/bin/lucidadl" if name == "lucidadl" else None,
    )
    with pytest.raises(ProviderError, match="starting with '-'"):
        amazon.download_track(
            unsafe_track.model_copy(update={"source": SourceType.amazon_music_track}),
            tmp_path,
            "safe_stem",
            AudioFormat.flac,
            mode=ProviderMode.external_cli,
        )

    multi = MultiProviderAdapter(
        secrets=_FakeSecrets({("tidal", "token"): "fake-token"}),  # type: ignore[arg-type]
        runner=_forbid_run,
        which_fn=lambda name: "/usr/bin/rip" if name == "rip" else None,
    )
    with pytest.raises(ProviderError, match="starting with '-'"):
        multi.download_track(
            unsafe_track.model_copy(update={"source": SourceType.tidal}),
            tmp_path,
            "safe_stem",
            AudioFormat.flac,
            mode=ProviderMode.external_cli,
        )

    with pytest.raises(ProviderError, match="starting with '-'"):
        open_in_picard([Path("-dangerous.wav")], which_fn=lambda _: "/usr/bin/picard")

    assert called is False


def test_picard_enricher_isrc_lookup() -> None:
    calls: list[dict[str, Any]] = []
    sleeps: list[float] = []

    def _fake_get(url: str, **kwargs: Any) -> _FakeResponse:
        calls.append({"url": url, **kwargs})
        return _FakeResponse(
            {
                "recordings": [
                    {
                        "id": "rec-mbid-1111",
                        "title": "Analog Horizons",
                        "length": 215000,
                        "isrcs": ["USND26000101"],
                        "artist-credit": [
                            {
                                "name": "Harborline",
                                "joinphrase": "",
                                "artist": {"id": "art-mbid-2222", "name": "Harborline"},
                            }
                        ],
                        "tags": [{"name": "downtempo", "count": 5}],
                        "releases": [
                            {
                                "id": "rel-mbid-3333",
                                "title": "Midnight Tape",
                                "date": "2026-04-12",
                                "artist-credit": [
                                    {
                                        "name": "Harborline",
                                        "joinphrase": "",
                                        "artist": {"id": "art-mbid-2222", "name": "Harborline"},
                                    }
                                ],
                                "release-group": {"id": "rg-mbid-4444"},
                                "label-info": [{"label": {"name": "Vermilion Records"}}],
                                "media": [
                                    {
                                        "position": 2,
                                        "track-count": 10,
                                        "track": [{"number": "3"}],
                                    }
                                ],
                            }
                        ],
                    }
                ]
            }
        )

    enricher = PicardMetadataEnricher(
        http_get=_fake_get,
        min_interval_sec=1.0,
        time_fn=lambda: 10.0,
        sleep_fn=sleeps.append,
    )
    track = TrackMetadata(
        id="t1",
        title="Analog Horizons",
        artists=["Harborline"],
        isrc="USND26000101",
    )
    result = enricher.enrich(track)

    assert result.matched is True
    assert result.match_method == "isrc"
    assert result.score == 100.0
    assert calls[0]["params"]["query"] == "isrc:USND26000101"
    enriched = result.track
    assert enriched.musicbrainz_recording_id == "rec-mbid-1111"
    assert enriched.musicbrainz_album_id == "rel-mbid-3333"
    assert enriched.musicbrainz_artist_id == "art-mbid-2222"
    assert enriched.musicbrainz_release_group_id == "rg-mbid-4444"
    assert enriched.album_artist == "Harborline"
    assert enriched.total_tracks == 10
    assert enriched.disc_number == 2
    assert enriched.total_discs == 1
    assert enriched.track_number == 3
    assert enriched.label == "Vermilion Records"
    assert enriched.year == 2026
    assert enriched.genre == "Downtempo"
    assert enriched.cover_url == "https://coverartarchive.org/release/rel-mbid-3333/front-500"


def test_picard_enricher_fuzzy_search_fallback() -> None:
    calls: list[dict[str, Any]] = []

    def _fake_get(url: str, **kwargs: Any) -> _FakeResponse:
        calls.append({"url": url, **kwargs})
        return _FakeResponse(
            {
                "recordings": [
                    {
                        "id": "rec-wrong",
                        "title": "Completely Different Track",
                        "artist-credit": [{"name": "Other Artist", "artist": {"id": "a0"}}],
                    },
                    {
                        "id": "rec-right",
                        "title": "Amber Static",
                        "artist-credit": [{"name": "Harborline", "artist": {"id": "a1"}}],
                        "releases": [
                            {
                                "id": "rel-right",
                                "title": "Night Signals",
                                "date": "2025-11-01",
                                "release-group": {"id": "rg-right"},
                            }
                        ],
                    },
                ]
            }
        )

    enricher = PicardMetadataEnricher(http_get=_fake_get, min_interval_sec=0.0)
    track = TrackMetadata(id="t2", title="Amber Static", artists=["Harborline"])
    result = enricher.enrich(track)

    assert result.matched is True
    assert result.match_method == "search"
    assert result.score is not None and result.score >= 78.0
    assert 'recording:"Amber Static"' in calls[0]["params"]["query"]
    assert result.track.musicbrainz_recording_id == "rec-right"
    assert result.track.musicbrainz_album_id == "rel-right"
    assert result.track.musicbrainz_release_group_id == "rg-right"


def test_picard_mutagen_wav_round_trip(tmp_path: Path) -> None:
    wav_file = tmp_path / "picard_sample.wav"
    _create_tiny_wav(wav_file)

    meta = TrackMetadata(
        id="p1",
        title="Signal Drift",
        artists=["Harborline"],
        album_artist="Harborline Collective",
        album="Midnight Tape",
        year=2026,
        track_number=3,
        total_tracks=10,
        disc_number=1,
        total_discs=2,
        genre="Electronic",
        label="Vermilion Records",
        isrc="USND26000199",
        musicbrainz_recording_id="rec-1234",
        musicbrainz_album_id="rel-5678",
        musicbrainz_artist_id="art-9012",
        musicbrainz_release_group_id="rg-3456",
    )
    embed_metadata(wav_file, meta)

    tagged = WAVE(str(wav_file))
    assert tagged.tags is not None
    assert tagged.tags["UFID:http://musicbrainz.org"].data == b"rec-1234"
    assert str(tagged.tags["TXXX:MusicBrainz Album Id"]) == "rel-5678"
    assert str(tagged.tags["TXXX:MusicBrainz Artist Id"]) == "art-9012"
    assert str(tagged.tags["TXXX:MusicBrainz Release Group Id"]) == "rg-3456"
    assert str(tagged.tags["TPE2"]) == "Harborline Collective"
    assert str(tagged.tags["TPUB"]) == "Vermilion Records"
    assert str(tagged.tags["TRCK"]) == "3/10"
    assert str(tagged.tags["TPOS"]) == "1/2"

    read_back = read_embedded_tags(wav_file)
    assert read_back.album_artist == "Harborline Collective"
    assert read_back.label == "Vermilion Records"
    assert read_back.track_number == 3
    assert read_back.total_tracks == 10
    assert read_back.disc_number == 1
    assert read_back.total_discs == 2
    assert read_back.musicbrainz_recording_id == "rec-1234"
    assert read_back.musicbrainz_album_id == "rel-5678"
    assert read_back.musicbrainz_artist_id == "art-9012"
    assert read_back.musicbrainz_release_group_id == "rg-3456"


def test_open_in_picard_missing_and_mocked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    wav_file = tmp_path / "launch.wav"
    _create_tiny_wav(wav_file)

    monkeypatch.setattr("needledrop.metadata.picard.find_picard_binary", lambda **_: None)
    with pytest.raises(ProviderDependencyError):
        open_in_picard([wav_file])

    launched: list[tuple[Any, dict[str, Any]]] = []

    def _fake_popen(cmd: Any, **kwargs: Any) -> object:
        launched.append((cmd, kwargs))
        return object()

    monkeypatch.setattr(
        "needledrop.metadata.picard.find_picard_binary",
        lambda **_: "/usr/bin/picard",
    )
    assert open_in_picard([wav_file], popen_fn=_fake_popen) is True
    assert launched == [([str("/usr/bin/picard"), str(wav_file)], {})]
    assert "shell" not in launched[0][1]


def test_api_metadata_enrich_and_health_picard(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("needledrop.server.find_picard_binary", lambda: "/usr/bin/picard")

    def _fake_enrich(self: PicardMetadataEnricher, track: TrackMetadata, **kwargs: Any) -> EnrichMetadataResponse:
        return EnrichMetadataResponse(
            track=track.model_copy(update={"musicbrainz_recording_id": "rec-api-001"}),
            matched=True,
            match_method="isrc",
            score=100.0,
        )

    monkeypatch.setattr(PicardMetadataEnricher, "enrich", _fake_enrich)
    client = TestClient(app)

    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["picard_available"] is True

    res = client.post(
        "/api/metadata/enrich",
        json={"id": "api-1", "title": "Analog Horizons", "artists": ["Harborline"]},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["matched"] is True
    assert body["match_method"] == "isrc"
    assert body["track"]["musicbrainz_recording_id"] == "rec-api-001"


def test_cli_tag_dry_run_json(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    wav_file = tmp_path / "cli_tag.wav"
    _create_tiny_wav(wav_file)

    code = run_cli(["tag", str(wav_file), "--dry-run", "--json"])
    assert code == int(ExitCode.OK)
    out = capsys.readouterr().out
    parsed = json.loads(out)
    assert isinstance(parsed, dict) or isinstance(parsed, list)
