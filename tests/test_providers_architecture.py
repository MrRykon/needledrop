"""Offline unit tests (100% mocked, no network) for NeedleDrop's multi-provider architecture."""

from __future__ import annotations

import json
import logging
import os
import stat
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from needledrop.__main__ import run_cli
from needledrop.config import (
    AppConfig,
    AppPaths,
    ConfigStore,
    JsonLogFormatter,
    SecretsStore,
    get_app_paths,
    migrate_legacy_file,
)
from needledrop.models import (
    AudioFormat,
    ExitCode,
    InspectResponse,
    ProviderMode,
    SourceType,
    TrackMetadata,
)
from needledrop.pipeline import (
    DeduplicationIndex,
    PipelineRunner,
    PlaylistConverter,
    build_ffmpeg_args,
    container_extension,
    export_playlist,
    parse_playlist_file,
    retry_with_backoff,
    track_fingerprint,
)
from needledrop.providers import (
    AmazonMusicAdapter,
    AppleMusicAdapter,
    MultiProviderAdapter,
    ProviderAuthError,
    ProviderDependencyError,
    ProviderError,
    ProviderRateLimitError,
    ProviderRegistry,
    SpotifyAdapter,
    create_default_registry,
    parse_amazon_music_url,
    parse_amz_xml,
    parse_apple_music_url,
)
from needledrop.server import app


class _FakeHttpResponse:
    def __init__(self, payload: dict[str, Any], status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self) -> dict[str, Any]:
        return self._payload


def _make_paths(tmp_path: Path) -> AppPaths:
    return AppPaths(
        config_dir=tmp_path / "config",
        cache_dir=tmp_path / "cache",
        data_dir=tmp_path / "data",
        log_dir=tmp_path / "logs",
    ).ensure_dirs()


# ---------------------------------------------------------------------------
# Config, XDG Paths, Secrets & Logging
# ---------------------------------------------------------------------------


def test_xdg_paths_and_env_overrides(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = tmp_path / "xdg_cfg"
    cache = tmp_path / "xdg_cache"
    data = tmp_path / "xdg_data"
    monkeypatch.setenv("NEEDLEDROP_CONFIG_DIR", str(cfg))
    monkeypatch.setenv("NEEDLEDROP_CACHE_DIR", str(cache))
    monkeypatch.setenv("NEEDLEDROP_DATA_DIR", str(data))

    paths = get_app_paths()
    assert paths.config_dir == cfg
    assert paths.cache_dir == cache
    assert paths.data_dir == data
    assert paths.credentials_file == cfg / "credentials.json"
    assert paths.dedup_db_file == cache / "dedup.sqlite3"
    assert paths.history_file == data / "history.json"


def test_legacy_migration(tmp_path: Path) -> None:
    legacy = tmp_path / "legacy_settings.json"
    target = tmp_path / "xdg" / "settings.json"
    legacy.write_text('{"ok": true}', encoding="utf-8")

    assert migrate_legacy_file(legacy, target) is True
    assert target.read_text(encoding="utf-8") == '{"ok": true}'
    # Second call should not overwrite existing target
    target.write_text('{"ok": false}', encoding="utf-8")
    assert migrate_legacy_file(legacy, target) is False
    assert target.read_text(encoding="utf-8") == '{"ok": false}'


def test_config_store_roundtrip(tmp_path: Path) -> None:
    store = ConfigStore(_make_paths(tmp_path))
    cfg = AppConfig(default_format=AudioFormat.alac, max_concurrency=4, normalize_audio=True)
    store.save(cfg)
    loaded = store.load()
    assert loaded.default_format == AudioFormat.alac
    assert loaded.max_concurrency == 4
    assert loaded.normalize_audio is True


def test_secrets_store_permissions_env_override_and_redaction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    secrets = SecretsStore(_make_paths(tmp_path))
    secrets.set("apple_music", "cookies_path", "/tmp/cookies.txt")
    secrets.set("qobuz", "token", "super-secret-value")

    if os.name == "posix":
        mode = stat.S_IMODE(secrets.file_path.stat().st_mode)
        assert mode == 0o600

    assert secrets.get("qobuz", "token") == "super-secret-value"
    monkeypatch.setenv("NEEDLEDROP_QOBUZ_TOKEN", "env-override-token")
    assert secrets.get("qobuz", "token") == "env-override-token"

    summary = secrets.redacted_summary()
    assert summary == {"apple_music": ["cookies_path"], "qobuz": ["token"]}
    assert "super-secret-value" not in json.dumps(summary)
    assert secrets.delete("qobuz", "token") is True
    assert secrets.delete("qobuz", "missing") is False


def test_json_log_formatter_redacts_secrets() -> None:
    formatter = JsonLogFormatter()
    record = logging.LogRecord(
        name="needledrop.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="Connected",
        args=(),
        exc_info=None,
    )
    record.provider = "qobuz"
    record.api_token = "DO_NOT_LEAK"
    record.cookies_path = "/secret/cookies.txt"

    data = json.loads(formatter.format(record))
    assert data["provider"] == "qobuz"
    assert data["api_token"] == "[REDACTED]"
    assert data["cookies_path"] == "[REDACTED]"
    assert "DO_NOT_LEAK" not in json.dumps(data)


# ---------------------------------------------------------------------------
# Provider Registry & Adapters
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("target", "expected_provider"),
    [
        ("https://open.spotify.com/track/4cOdK2wGLETKBW3PvgPWqT", "spotify"),
        ("spotify:album:1ATL5GLyefJaxhQzSPVrLX", "spotify"),
        ("https://music.apple.com/us/album/midnight-tape/123456789", "apple_music"),
        ("https://music.apple.com/es/album/midnight-tape/123456789?i=98765", "apple_music"),
        ("https://music.amazon.com/albums/B0EXAMPLE1", "amazon_music"),
        ("/home/user/Downloads/purchase.amz", "amazon_music"),
        ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "multi_provider"),
        ("https://open.qobuz.com/album/abc123", "multi_provider"),
        ("https://listen.tidal.com/track/12345", "multi_provider"),
        ("https://www.deezer.com/track/67890", "multi_provider"),
        ("https://soundcloud.com/artist/track", "multi_provider"),
        ("https://artist.bandcamp.com/track/demo", "multi_provider"),
        ("Harborline Analog Horizons", "multi_provider"),
    ],
)
def test_registry_routing(target: str, expected_provider: str, tmp_path: Path) -> None:
    registry = create_default_registry(secrets=SecretsStore(_make_paths(tmp_path)))
    adapter = registry.resolve(target)
    assert adapter.name == expected_provider


def test_spotify_adapter_modes_and_mocked_hooks(tmp_path: Path) -> None:
    secrets = SecretsStore(_make_paths(tmp_path))
    sample = TrackMetadata(
        id="sp1",
        title="Analog Horizons",
        artists=["Harborline"],
        source=SourceType.spotify_track,
        source_url="https://open.spotify.com/track/4cOdK2wGLETKBW3PvgPWqT",
    )
    adapter = SpotifyAdapter(
        secrets=secrets,
        inspector_fn=lambda url: InspectResponse(
            source=SourceType.spotify_track,
            collection_title=sample.title,
            tracks=[sample],
        ),
        downloader_fn=lambda track, dest, stem, fmt, br, ff: dest / f"{stem}.{fmt.value}",
    )

    inspected = adapter.inspect(sample.source_url)
    assert len(inspected.tracks) == 1
    assert inspected.tracks[0].title == "Analog Horizons"

    with pytest.raises(ProviderAuthError):
        adapter.inspect(sample.source_url, mode=ProviderMode.authenticated_direct)

    secrets.set("spotify", "client_id", "cid")
    secrets.set("spotify", "client_secret", "csec")
    assert adapter.inspect(sample.source_url, mode=ProviderMode.authenticated_direct).tracks[0].id == "sp1"


def test_apple_music_adapter_url_parsing_lookup_and_external_cli(tmp_path: Path) -> None:
    parsed = parse_apple_music_url(
        "https://music.apple.com/us/album/midnight-tape/111222?i=333444"
    )
    assert parsed == {"storefront": "us", "kind": "song", "id": "333444"}

    fake_payload = {
        "results": [
            {"wrapperType": "collection", "collectionName": "Midnight Tape"},
            {
                "wrapperType": "track",
                "kind": "song",
                "trackId": 333444,
                "trackName": "Analog Horizons",
                "artistName": "Harborline",
                "collectionName": "Midnight Tape",
                "releaseDate": "2026-05-01T07:00:00Z",
                "trackNumber": 1,
                "primaryGenreName": "Electronic",
                "trackTimeMillis": 248000,
                "artworkUrl100": "https://is1-ssl.mzstatic.com/image/thumb/100x100bb.jpg",
                "trackViewUrl": "https://music.apple.com/us/album/midnight-tape/111222?i=333444",
            },
        ]
    }
    secrets = SecretsStore(_make_paths(tmp_path))
    adapter = AppleMusicAdapter(
        secrets=secrets,
        http_get=lambda *a, **kw: _FakeHttpResponse(fake_payload),
        which_fn=lambda _: None,
    )
    res = adapter.inspect("https://music.apple.com/us/album/midnight-tape/111222?i=333444")
    assert res.source == SourceType.apple_music_track
    assert len(res.tracks) == 1
    assert res.tracks[0].title == "Analog Horizons"
    assert res.tracks[0].year == 2026
    assert res.tracks[0].cover_url is not None
    assert "1000x1000bb.jpg" in res.tracks[0].cover_url

    # Playlists require external_cli + cookies
    with pytest.raises(ProviderAuthError):
        adapter.inspect("https://music.apple.com/us/playlist/chill/pl.u-12345")

    # Missing gamdl raises ProviderDependencyError
    with pytest.raises(ProviderDependencyError):
        adapter.inspect(
            "https://music.apple.com/us/album/midnight-tape/111222",
            mode=ProviderMode.external_cli,
        )


def test_amazon_music_adapter_amz_xml_and_cli_validation(tmp_path: Path) -> None:
    assert parse_amazon_music_url("https://music.amazon.com/albums/B0TEST1234") == {
        "host": "music.amazon.com",
        "kind": "albums",
        "id": "B0TEST1234",
    }

    amz_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <playlist version="1">
      <trackList>
        <track>
          <title>Amber Static</title>
          <creator>Harborline</creator>
          <album>Midnight Tape</album>
          <trackNum>2</trackNum>
          <duration>214000</duration>
          <genre>Downtempo</genre>
          <image>https://example.com/cover.jpg</image>
          <meta rel="http://www.amazon.com/dmusic/ASIN">B0AMZ0002</meta>
        </track>
      </trackList>
    </playlist>"""
    tracks = parse_amz_xml(amz_xml, source_path="/tmp/test.amz")
    assert len(tracks) == 1
    assert tracks[0].id == "B0AMZ0002"
    assert tracks[0].title == "Amber Static"
    assert tracks[0].duration_sec == 214
    assert tracks[0].source == SourceType.amazon_amz_file

    # Reject DOCTYPE / ENTITY payloads
    with pytest.raises(ProviderError):
        parse_amz_xml('<!DOCTYPE foo [<!ENTITY xxe "bad">]><playlist/>')

    amz_file = tmp_path / "order.amz"
    amz_file.write_text(amz_xml, encoding="utf-8")
    adapter = AmazonMusicAdapter(
        secrets=SecretsStore(_make_paths(tmp_path)),
        which_fn=lambda _: None,
    )
    inspected = adapter.inspect(str(amz_file))
    assert inspected.source == SourceType.amazon_amz_file
    assert inspected.tracks[0].title == "Amber Static"

    with pytest.raises(ProviderDependencyError):
        adapter.download_track(
            inspected.tracks[0],
            tmp_path / "out",
            "test",
            AudioFormat.mp3,
            mode=ProviderMode.external_cli,
        )


def test_multi_provider_adapter_classification_and_validation(tmp_path: Path) -> None:
    secrets = SecretsStore(_make_paths(tmp_path))
    adapter = MultiProviderAdapter(secrets=secrets, which_fn=lambda _: None)
    assert adapter.classify("https://open.qobuz.com/track/123") == SourceType.qobuz
    assert adapter.classify("https://listen.tidal.com/album/456") == SourceType.tidal
    assert adapter.classify("https://www.deezer.com/track/789") == SourceType.deezer
    assert adapter.classify("https://soundcloud.com/foo/bar") == SourceType.soundcloud
    assert adapter.classify("https://foo.bandcamp.com/album/baz") == SourceType.bandcamp
    assert adapter.classify("https://www.youtube.com/playlist?list=PL123") == SourceType.youtube_playlist

    with pytest.raises(ProviderDependencyError):
        adapter.inspect("https://open.qobuz.com/track/123", mode=ProviderMode.external_cli)

    adapter_with_rip = MultiProviderAdapter(
        secrets=secrets,
        which_fn=lambda name: "/usr/bin/rip" if name == "rip" else None,
    )
    with pytest.raises(ProviderAuthError):
        adapter_with_rip.inspect("https://open.qobuz.com/track/123", mode=ProviderMode.external_cli)


# ---------------------------------------------------------------------------
# Pipeline: Backoff, Dedup, Converter, Runner & Playlist Converter
# ---------------------------------------------------------------------------


def test_retry_with_backoff_recovers_and_exhausts() -> None:
    sleeps: list[float] = []
    calls = 0

    def _flaky() -> str:
        nonlocal calls
        calls += 1
        if calls < 3:
            raise ProviderRateLimitError("429")
        return "ok"

    val, attempts = retry_with_backoff(
        _flaky,
        max_attempts=3,
        base_delay=0.1,
        jitter=0.0,
        sleep_fn=sleeps.append,
    )
    assert val == "ok"
    assert attempts == 3
    assert sleeps == [0.1, 0.2]

    with pytest.raises(ProviderRateLimitError):
        retry_with_backoff(
            lambda: (_ for _ in ()).throw(ProviderRateLimitError("always")),
            max_attempts=2,
            base_delay=0.05,
            jitter=0.0,
            sleep_fn=sleeps.append,
        )


def test_dedup_index_isrc_and_metadata_fingerprint(tmp_path: Path) -> None:
    db = DeduplicationIndex(tmp_path / "dedup.sqlite3")
    t1 = TrackMetadata(id="a", title="Analog Horizons", artists=["Harborline"], isrc="usnd26000101")
    t2 = TrackMetadata(id="b", title="Analog Horizons (Remaster)", artists=["Harborline"], isrc="USND26000101")
    assert track_fingerprint(t1) == track_fingerprint(t2)

    out_file = tmp_path / "track.flac"
    out_file.write_bytes(b"audio")
    db.record(t1, AudioFormat.flac, out_file)

    assert db.find_existing(t2, AudioFormat.flac) == out_file
    assert db.find_existing(t2, AudioFormat.mp3) is None
    assert db.count() == 1


def test_converter_args_and_extensions(tmp_path: Path) -> None:
    src = tmp_path / "in.wav"
    assert container_extension(AudioFormat.alac) == ".m4a"
    assert container_extension(AudioFormat.aac) == ".m4a"
    assert container_extension(AudioFormat.flac) == ".flac"

    alac_args = build_ffmpeg_args(src, tmp_path / "out.m4a", AudioFormat.alac, normalize=True)
    assert "alac" in alac_args
    assert "loudnorm=I=-14:TP=-1.5:LRA=11" in alac_args

    mp3_args = build_ffmpeg_args(src, tmp_path / "out.mp3", AudioFormat.mp3, bitrate="192k")
    assert "libmp3lame" in mp3_args
    assert "192k" in mp3_args

    opus_args = build_ffmpeg_args(src, tmp_path / "out.opus", AudioFormat.opus)
    assert "libopus" in opus_args


def test_pipeline_runner_dry_run_parallel_dedup_and_partial_failure(tmp_path: Path) -> None:
    paths = _make_paths(tmp_path)
    out_dir = tmp_path / "music"
    dedup = DeduplicationIndex(paths.dedup_db_file)

    t_ok = TrackMetadata(
        id="ok-1",
        title="Analog Horizons",
        artists=["Harborline"],
        source=SourceType.spotify_track,
        isrc="USND26000101",
    )
    t_dup = TrackMetadata(
        id="ok-2",
        title="Analog Horizons",
        artists=["Harborline"],
        source=SourceType.spotify_track,
        isrc="USND26000101",
    )
    t_fail = TrackMetadata(
        id="fail-1",
        title="Broken Track",
        artists=["Harborline"],
        source=SourceType.spotify_track,
        isrc="USND26009999",
    )

    def _fake_dl(track: TrackMetadata, dest: Path, stem: str, fmt: AudioFormat, br: str, ff: str | None) -> Path:
        if track.id == "fail-1":
            raise ProviderError("Permanent failure")
        target = dest / f"{stem}.{fmt.value}"
        target.write_bytes(b"fake-audio")
        return target

    reg = ProviderRegistry()
    reg.register(SpotifyAdapter(secrets=SecretsStore(paths), downloader_fn=_fake_dl))

    cfg = AppConfig(max_concurrency=2, max_retries=1, save_lrc_file=True)
    runner = PipelineRunner(
        registry=reg,
        config=cfg,
        dedup_index=dedup,
        ffmpeg_resolver=lambda: ("/usr/bin/ffmpeg", "system"),
        tag_embedder=lambda *a, **kw: None,
        cover_fetcher=lambda _: None,
        lyrics_fetcher=lambda _: "[00:01.00] Hello world",
        sleep_fn=lambda _: None,
    )

    # Dry run creates no files
    dry = runner.run([t_ok], fmt=AudioFormat.flac, output_dir=out_dir, dry_run=True)
    assert dry.results[0].status == "dry_run"
    assert not (out_dir / "Harborline - Analog Horizons.flac").exists()

    # Real mocked run: t_ok succeeds (+ writes .lrc), t_fail fails
    summary = runner.run([t_ok, t_fail], fmt=AudioFormat.flac, output_dir=out_dir)
    assert summary.completed == 1
    assert summary.failed == 1
    assert (out_dir / "Harborline - Analog Horizons.lrc").exists()

    # Running t_dup skips via SQLite ISRC dedup
    dedup_summary = runner.run([t_dup], fmt=AudioFormat.flac, output_dir=out_dir)
    assert dedup_summary.skipped_duplicates == 1
    assert dedup_summary.completed == 0


def test_playlist_converter_and_io(tmp_path: Path) -> None:
    source = [
        TrackMetadata(id="s1", title="Analog Horizons", artists=["Harborline"], isrc="USND26000101"),
        TrackMetadata(id="s2", title="Amber Static", artists=["Harborline"]),
        TrackMetadata(id="s3", title="Analog Horizons", artists=["Harborline"], isrc="USND26000101"),
        TrackMetadata(id="s4", title="Unknown Mystery Song", artists=["Nobody"]),
    ]
    catalog = [
        TrackMetadata(id="c1", title="Analog Horizons (LP)", artists=["Harborline"], isrc="USND26000101"),
        TrackMetadata(id="c2", title="Amber Static", artists=["Harborline"]),
    ]
    report = PlaylistConverter().match_tracks(source, catalog, threshold=82.0)
    assert report.duplicates_skipped == 1
    assert len(report.matched) == 2
    assert report.matched[0].method == "isrc"
    assert report.matched[1].method == "fuzzy"
    assert len(report.unmatched) == 1

    m3u_path = tmp_path / "list.m3u"
    json_path = tmp_path / "list.json"
    export_playlist([m.matched for m in report.matched], m3u_path, fmt="m3u")
    export_playlist([m.matched for m in report.matched], json_path, fmt="json")
    assert len(parse_playlist_file(m3u_path)) == 2
    assert len(parse_playlist_file(json_path)) == 2


# ---------------------------------------------------------------------------
# CLI & FastAPI /api/providers
# ---------------------------------------------------------------------------


def test_cli_subcommands_and_exit_codes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("NEEDLEDROP_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("NEEDLEDROP_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("NEEDLEDROP_DATA_DIR", str(tmp_path / "data"))

    assert run_cli(["providers", "--json"]) == int(ExitCode.OK)
    providers = json.loads(capsys.readouterr().out)
    names = {p["name"] for p in providers}
    assert {"spotify", "apple_music", "amazon_music", "multi_provider"} <= names

    assert run_cli(["config", "paths", "--json"]) == int(ExitCode.OK)
    paths_out = json.loads(capsys.readouterr().out)
    assert paths_out["config_dir"] == str(tmp_path / "cfg")

    # Mocked dry-run download
    sample = TrackMetadata(
        id="t1",
        title="Analog Horizons",
        artists=["Harborline"],
        source=SourceType.spotify_track,
        source_url="https://open.spotify.com/track/4cOdK2wGLETKBW3PvgPWqT",
    )
    reg = ProviderRegistry()
    reg.register(
        SpotifyAdapter(
            secrets=SecretsStore(get_app_paths()),
            inspector_fn=lambda url: InspectResponse(
                source=SourceType.spotify_track, collection_title=sample.title, tracks=[sample]
            ),
        )
    )
    rc = run_cli(
        ["download", sample.source_url, "--dry-run", "--format", "alac", "--json"],
        registry=reg,
    )
    assert rc == int(ExitCode.OK)
    dl_out = json.loads(capsys.readouterr().out)
    assert dl_out["dry_run"] is True
    assert dl_out["results"][0]["output_path"].endswith(".m4a")


def test_api_providers_endpoint() -> None:
    client = TestClient(app)
    res = client.get("/api/providers")
    assert res.status_code == 200
    data = res.json()
    names = {item["name"] for item in data}
    assert {"spotify", "apple_music", "amazon_music", "multi_provider"} <= names
