"""Command-line entrypoint for NeedleDrop (server + multi-provider CLI subcommands)."""

from __future__ import annotations

import argparse
import json
import sys
import threading
import webbrowser
from pathlib import Path
from typing import Optional, Sequence

import uvicorn

from needledrop.config import (
    ConfigStore,
    SecretsStore,
    configure_logging,
    get_app_paths,
)
from needledrop.downloader import embed_metadata, read_embedded_tags
from needledrop.metadata import PicardMetadataEnricher, open_in_picard
from needledrop.models import AudioFormat, ExitCode, ProviderMode, TrackMetadata
from needledrop.pipeline import (
    DeduplicationIndex,
    PipelineRunner,
    PlaylistConverter,
    export_playlist,
    parse_playlist_file,
)
from needledrop.providers import (
    ProviderAuthError,
    ProviderDependencyError,
    ProviderError,
    ProviderRateLimitError,
    ProviderRegistry,
    create_default_registry,
)

_SUBCOMMANDS = frozenset(
    {"serve", "inspect", "download", "convert-playlist", "providers", "config", "tag"}
)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="needledrop",
        description="NeedleDrop — multi-provider lossless audio downloader & studio UI.",
    )
    parser.add_argument(
        "--log-format",
        choices=("text", "json"),
        default="text",
        help="Structured log format (default: text)",
    )
    parser.add_argument("--verbose", action="store_true", help="Enable debug logging")
    parser.add_argument("--dry-run", action="store_true", help="Plan operations without downloading or writing files")

    subparsers = parser.add_subparsers(dest="command")

    # serve
    serve_p = subparsers.add_parser("serve", help="Launch the NeedleDrop web/desktop UI server")
    serve_p.add_argument("--host", default="127.0.0.1", help="Host address to bind (default: 127.0.0.1)")
    serve_p.add_argument("--port", type=int, default=8000, help="Port to listen on (default: 8000)")
    serve_p.add_argument("--open", action="store_true", help="Open NeedleDrop in the default web browser")

    # inspect
    inspect_p = subparsers.add_parser("inspect", help="Inspect a URL, .amz file, or search query")
    inspect_p.add_argument("target", help="Spotify/Apple Music/Amazon/YouTube/etc. URL, .amz file, or query")
    inspect_p.add_argument("--provider", help="Force a specific provider adapter")
    inspect_p.add_argument(
        "--mode",
        choices=[m.value for m in ProviderMode],
        help="Provider execution mode",
    )
    inspect_p.add_argument("--json", action="store_true", help="Print JSON output")

    # download
    dl_p = subparsers.add_parser("download", help="Download a track, album, playlist, or .amz descriptor")
    dl_p.add_argument("target", help="URL, local .amz file, or search query")
    dl_p.add_argument("--provider", help="Force a specific provider adapter")
    dl_p.add_argument(
        "--mode",
        choices=[m.value for m in ProviderMode],
        help="Provider execution mode",
    )
    dl_p.add_argument(
        "--format",
        choices=[f.value for f in AudioFormat],
        default=None,
        help="Output audio format",
    )
    dl_p.add_argument("--output-dir", default=None, help="Destination library directory")
    dl_p.add_argument("--concurrency", type=int, default=None, help="Parallel worker count")
    dl_p.add_argument("--lrc", action="store_true", help="Export sidecar .lrc lyrics files")
    dl_p.add_argument("--normalize", action="store_true", help="Normalize audio loudness (-14 LUFS)")
    dl_p.add_argument("--picard", action="store_true", help="Enrich metadata via MusicBrainz / Picard tag standard")
    dl_p.add_argument("--no-dedup", action="store_true", help="Disable SQLite hash/ISRC deduplication")
    dl_p.add_argument("--dry-run", action="store_true", help="Show planned output without downloading")
    dl_p.add_argument("--json", action="store_true", help="Print JSON summary")

    # tag
    tag_p = subparsers.add_parser(
        "tag",
        help="Inspect, MusicBrainz-enrich, or open local audio files in MusicBrainz Picard",
    )
    tag_p.add_argument("files", nargs="+", help="Audio file paths to inspect or tag")
    tag_p.add_argument("--enrich", action="store_true", help="Look up MusicBrainz metadata and write Picard tags")
    tag_p.add_argument("--open-in-picard", action="store_true", help="Open files in local MusicBrainz Picard app")
    tag_p.add_argument("--dry-run", action="store_true", help="Inspect/match without modifying files")
    tag_p.add_argument("--json", action="store_true", help="Print JSON output")

    # convert-playlist
    conv_p = subparsers.add_parser(
        "convert-playlist",
        help="Match and convert a playlist file (.m3u/.json/.txt) against a target catalog JSON",
    )
    conv_p.add_argument("source_file", help="Source playlist file (.m3u, .m3u8, .json, .txt)")
    conv_p.add_argument("--target-catalog", required=True, help="Target catalog JSON file")
    conv_p.add_argument("--output", default=None, help="Output playlist path")
    conv_p.add_argument("--format", choices=("m3u", "json", "txt"), default="m3u")
    conv_p.add_argument("--threshold", type=float, default=82.0, help="Fuzzy match threshold (0-100)")
    conv_p.add_argument("--json", action="store_true", help="Print JSON conversion report")

    # providers
    prov_p = subparsers.add_parser("providers", help="List available provider adapters and capabilities")
    prov_p.add_argument("--json", action="store_true", help="Print JSON output")

    # config
    cfg_p = subparsers.add_parser("config", help="Inspect XDG paths, configuration, and secret keys")
    cfg_sub = cfg_p.add_subparsers(dest="config_action")
    paths_p = cfg_sub.add_parser("paths", help="Show resolved XDG/OS config, cache, data, and log paths")
    paths_p.add_argument("--json", action="store_true", help="Print JSON output")
    show_p = cfg_sub.add_parser("show", help="Show active configuration and redacted secret keys")
    show_p.add_argument("--json", action="store_true", help="Print JSON output")

    return parser


def _map_provider_error(exc: Exception) -> ExitCode:
    if isinstance(exc, ProviderAuthError):
        return ExitCode.AUTH_REQUIRED
    if isinstance(exc, ProviderDependencyError):
        return ExitCode.DEPENDENCY_MISSING
    if isinstance(exc, ProviderRateLimitError):
        return ExitCode.NETWORK_ERROR
    if isinstance(exc, (ConnectionError, TimeoutError)):
        return ExitCode.NETWORK_ERROR
    return ExitCode.ERROR


def run_cli(
    argv: Optional[Sequence[str]] = None,
    *,
    registry: Optional[ProviderRegistry] = None,
    config_store: Optional[ConfigStore] = None,
    secrets_store: Optional[SecretsStore] = None,
) -> int:
    """Execute the NeedleDrop CLI and return a standardized ExitCode integer."""
    raw_args = list(sys.argv[1:] if argv is None else argv)

    # Backwards compatibility: `needledrop --port 8000 --open` defaults to `serve`
    if not raw_args:
        raw_args = ["serve"]
    elif raw_args[0] not in _SUBCOMMANDS and raw_args[0] not in {"-h", "--help"}:
        # Only prepend `serve` if legacy server flags are passed directly
        legacy_flags = {"--host", "--port", "--open"}
        if any(tok.split("=", 1)[0] in legacy_flags for tok in raw_args):
            raw_args = ["serve", *raw_args]

    parser = _build_parser()
    try:
        args = parser.parse_args(raw_args)
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else ExitCode.USAGE_ERROR
        return int(code)

    logger = configure_logging(fmt=args.log_format, verbose=args.verbose)
    paths = get_app_paths()
    c_store = config_store or ConfigStore(paths)
    s_store = secrets_store or SecretsStore(paths)
    cfg = c_store.load()
    reg = registry or create_default_registry(config=cfg, secrets=s_store)

    if args.command in (None, "serve"):
        host = getattr(args, "host", "127.0.0.1")
        port = getattr(args, "port", 8000)
        if getattr(args, "open", False):
            url = f"http://{host}:{port}"
            threading.Timer(1.0, lambda: webbrowser.open(url)).start()
        uvicorn.run("needledrop.server:app", host=host, port=port, reload=False)
        return int(ExitCode.OK)

    if args.command == "providers":
        caps = [c.model_dump(mode="json") for c in reg.list_capabilities()]
        if args.json:
            print(json.dumps(caps, indent=2))
        else:
            for cap in caps:
                modes = ", ".join(cap["supported_modes"])
                auth_note = "auth for direct" if cap["requires_auth_for_direct"] else "no auth"
                print(f"- {cap['name']} ({cap['display_name']}): modes=[{modes}] ({auth_note})")
        return int(ExitCode.OK)

    if args.command == "config":
        action = args.config_action or "paths"
        if action == "paths":
            data = paths.as_dict()
            if getattr(args, "json", False):
                print(json.dumps(data, indent=2))
            else:
                for k, v in data.items():
                    print(f"{k}: {v}")
            return int(ExitCode.OK)
        if action == "show":
            payload = {
                "paths": paths.as_dict(),
                "config": cfg.model_dump(mode="json"),
                "secrets_present": s_store.redacted_summary(),
            }
            if getattr(args, "json", False):
                print(json.dumps(payload, indent=2))
            else:
                print(json.dumps(payload, indent=2))
            return int(ExitCode.OK)
        return int(ExitCode.USAGE_ERROR)

    if args.command == "inspect":
        mode = ProviderMode(args.mode) if args.mode else None
        try:
            adapter = reg.get(args.provider) if args.provider else reg.resolve(args.target)
            result = adapter.inspect(args.target, mode=mode)
        except ProviderError as exc:
            logger.error("%s", exc)
            return int(_map_provider_error(exc))
        except Exception as exc:  # noqa: BLE001
            logger.error("Inspect failed: %s", exc)
            return int(_map_provider_error(exc))

        if args.json:
            print(json.dumps(result.model_dump(mode="json"), indent=2))
        else:
            print(f"Provider: {adapter.name} | Source: {result.source.value} | Tracks: {len(result.tracks)}")
            for i, track in enumerate(result.tracks, start=1):
                artists = ", ".join(track.artists) or "Unknown Artist"
                print(f"  {i:02d}. {artists} - {track.title}")
        return int(ExitCode.OK)

    if args.command == "download":
        mode = ProviderMode(args.mode) if args.mode else None
        fmt = AudioFormat(args.format) if args.format else cfg.default_format
        out_dir = Path(args.output_dir or cfg.download_dir or Path.home() / "Music" / "NeedleDrop").expanduser()
        is_dry_run = bool(args.dry_run)
        try:
            adapter = reg.get(args.provider) if args.provider else reg.resolve(args.target)
            inspected = adapter.inspect(args.target, mode=mode)
        except ProviderError as exc:
            logger.error("%s", exc)
            return int(_map_provider_error(exc))
        except Exception as exc:  # noqa: BLE001
            logger.error("Download inspect failed: %s", exc)
            return int(_map_provider_error(exc))

        dedup = DeduplicationIndex(paths.dedup_db_file)
        runner = PipelineRunner(registry=reg, config=cfg, dedup_index=dedup)
        summary = runner.run(
            inspected.tracks,
            fmt=fmt,
            output_dir=out_dir,
            mode=mode,
            dry_run=is_dry_run,
            max_concurrency=args.concurrency,
            deduplicate=not args.no_dedup,
            save_lrc=True if args.lrc else None,
            normalize_audio=True if args.normalize else None,
            enrich_musicbrainz=True if args.picard else None,
        )
        if args.json:
            print(json.dumps(summary.model_dump(mode="json"), indent=2))
        else:
            print(
                f"Summary (dry_run={summary.dry_run}): total={summary.total} "
                f"completed={summary.completed} skipped={summary.skipped_duplicates} failed={summary.failed}"
            )
            for item in summary.results:
                print(f"  [{item.status}] {item.provider}: {item.title} -> {item.output_path or item.error}")
        if summary.failed == 0:
            return int(ExitCode.OK)
        if summary.completed > 0 or summary.skipped_duplicates > 0:
            return int(ExitCode.PARTIAL_FAILURE)
        return int(ExitCode.ERROR)

    if args.command == "tag":
        paths_list = [Path(f).expanduser() for f in args.files]
        enricher = PicardMetadataEnricher() if args.enrich else None
        report_items: list[dict[str, object]] = []
        failed = 0

        for fpath in paths_list:
            try:
                current = read_embedded_tags(fpath)
                entry: dict[str, object] = {
                    "file": str(fpath),
                    "tags": current.model_dump(mode="json"),
                    "enriched": False,
                    "written": False,
                }
                if enricher is not None:
                    meta = TrackMetadata(
                        id=fpath.stem,
                        title=current.title or fpath.stem,
                        artists=current.artists,
                        album=current.album,
                        album_artist=current.album_artist,
                        year=current.year,
                        track_number=current.track_number,
                        total_tracks=current.total_tracks,
                        disc_number=current.disc_number,
                        total_discs=current.total_discs,
                        genre=current.genre,
                        label=current.label,
                        isrc=current.isrc,
                        musicbrainz_recording_id=current.musicbrainz_recording_id,
                        musicbrainz_album_id=current.musicbrainz_album_id,
                        musicbrainz_artist_id=current.musicbrainz_artist_id,
                        musicbrainz_release_group_id=current.musicbrainz_release_group_id,
                    )
                    res = enricher.enrich(meta)
                    entry["enriched"] = res.matched
                    entry["match_method"] = res.match_method
                    entry["score"] = res.score
                    if res.matched and not args.dry_run:
                        embed_metadata(fpath, res.track)
                        entry["written"] = True
                        entry["tags"] = read_embedded_tags(fpath).model_dump(mode="json")
                report_items.append(entry)
            except Exception as exc:  # noqa: BLE001
                failed += 1
                logger.error("Tag operation failed for %s: %s", fpath, exc)
                report_items.append({"file": str(fpath), "error": str(exc)})

        if args.open_in_picard and not args.dry_run:
            try:
                open_in_picard(paths_list)
            except ProviderError as exc:
                logger.error("%s", exc)
                return int(_map_provider_error(exc))
            except FileNotFoundError as exc:
                logger.error("%s", exc)
                return int(ExitCode.USAGE_ERROR)

        if args.json:
            print(json.dumps(report_items, indent=2))
        else:
            for item in report_items:
                if "error" in item:
                    print(f"[error] {item['file']}: {item['error']}")
                else:
                    status = "enriched & written" if item["written"] else ("enriched (dry-run)" if item["enriched"] else "inspected")
                    print(f"[{status}] {item['file']}")
        return int(ExitCode.OK if failed == 0 else ExitCode.PARTIAL_FAILURE if failed < len(paths_list) else ExitCode.ERROR)

    if args.command == "convert-playlist":
        try:
            source_tracks = parse_playlist_file(Path(args.source_file))
            catalog_tracks = parse_playlist_file(Path(args.target_catalog))
        except (OSError, ValueError) as exc:
            logger.error("Playlist load error: %s", exc)
            return int(ExitCode.USAGE_ERROR)

        report = PlaylistConverter().match_tracks(
            source_tracks,
            catalog_tracks,
            threshold=args.threshold,
        )
        if args.output and not args.dry_run:
            export_playlist(
                [m.matched for m in report.matched],
                Path(args.output),
                fmt=args.format,
            )
        if args.json:
            print(json.dumps(report.model_dump(mode="json"), indent=2))
        else:
            print(
                f"Matched {len(report.matched)}/{report.total_source} "
                f"(unmatched={len(report.unmatched)}, duplicates_skipped={report.duplicates_skipped})"
            )
        return int(ExitCode.OK)

    parser.print_help()
    return int(ExitCode.USAGE_ERROR)


def main() -> None:
    """Console script entrypoint."""
    raise SystemExit(run_cli())


if __name__ == "__main__":
    main()
