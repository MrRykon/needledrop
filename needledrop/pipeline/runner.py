"""Normalized concurrent download, retry, transcode, tagging, and dedup pipeline runner."""

from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Callable, Optional

from needledrop.config.store import AppConfig
from needledrop.downloader import (
    _fetch_cover_bytes,
    _fetch_lyrics,
    embed_metadata,
    render_output_stem,
    resolve_ffmpeg_path,
    resolve_track_dir,
)
from needledrop.metadata import PicardMetadataEnricher
from needledrop.models import (
    AudioFormat,
    PipelineSummary,
    ProviderMode,
    TrackMetadata,
    TrackPipelineResult,
)
from needledrop.pipeline.backoff import retry_with_backoff
from needledrop.pipeline.converter import container_extension, transcode_audio
from needledrop.pipeline.dedup import DeduplicationIndex, track_fingerprint
from needledrop.providers.registry import ProviderRegistry

logger = logging.getLogger("needledrop.pipeline")


class PipelineRunner:
    """Orchestrate multi-provider downloads through a single normalized output pipeline."""

    def __init__(
        self,
        registry: ProviderRegistry,
        config: AppConfig,
        dedup_index: DeduplicationIndex,
        *,
        ffmpeg_resolver: Callable[[], tuple[Optional[str], str]] = resolve_ffmpeg_path,
        tag_embedder: Callable[..., Any] = embed_metadata,
        cover_fetcher: Callable[[Optional[str]], Optional[bytes]] = _fetch_cover_bytes,
        lyrics_fetcher: Callable[[TrackMetadata], Optional[str]] = _fetch_lyrics,
        metadata_enricher: Optional[PicardMetadataEnricher] = None,
        transcoder: Callable[..., Path] = transcode_audio,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self.registry = registry
        self.config = config
        self.dedup_index = dedup_index
        self._ffmpeg_resolver = ffmpeg_resolver
        self._tag_embedder = tag_embedder
        self._cover_fetcher = cover_fetcher
        self._lyrics_fetcher = lyrics_fetcher
        self._metadata_enricher = metadata_enricher
        self._transcoder = transcoder
        self._sleep_fn = sleep_fn

    def _process_one(
        self,
        track: TrackMetadata,
        *,
        fmt: AudioFormat,
        output_dir: Path,
        mode: Optional[ProviderMode],
        dry_run: bool,
        deduplicate: bool,
        save_lrc: bool,
        normalize_audio: bool,
        enrich_musicbrainz: bool,
        ffmpeg_path: Optional[str],
    ) -> TrackPipelineResult:
        adapter = self.registry.resolve_for_source(track.source)
        fp = track_fingerprint(track)
        track_dir = resolve_track_dir(output_dir, self.config.folder_structure, track)
        stem = render_output_stem(self.config.output_template, track)
        ext = container_extension(fmt)
        planned_path = track_dir / f"{stem}{ext}"

        if deduplicate:
            existing = self.dedup_index.find_existing(track, fmt)
            if existing is not None:
                logger.info(
                    "Skipping duplicate track",
                    extra={"provider": adapter.name, "track_id": track.id, "path": str(existing)},
                )
                return TrackPipelineResult(
                    track_id=track.id,
                    title=track.title,
                    provider=adapter.name,
                    status="skipped_duplicate",
                    output_path=str(existing),
                    fingerprint=fp,
                    attempts=0,
                )

        if dry_run:
            return TrackPipelineResult(
                track_id=track.id,
                title=track.title,
                provider=adapter.name,
                status="dry_run",
                output_path=str(planned_path),
                fingerprint=fp,
                attempts=0,
            )

        try:
            def _do_download() -> Path:
                return adapter.download_track(
                    track,
                    track_dir,
                    stem,
                    fmt,
                    mode=mode,
                    bitrate=self.config.bitrate,
                    ffmpeg_path=ffmpeg_path,
                )

            produced, attempts = retry_with_backoff(
                _do_download,
                max_attempts=self.config.max_retries,
                base_delay=self.config.backoff_base_sec,
                sleep_fn=self._sleep_fn,
            )

            # Transcode/normalize if container differs or loudness normalization requested
            if produced.suffix.lower() != ext or normalize_audio:
                if not ffmpeg_path:
                    raise RuntimeError("FFmpeg is required for conversion or normalization.")
                target_file = planned_path if produced != planned_path else track_dir / f".{stem}.norm{ext}"
                self._transcoder(
                    produced,
                    target_file,
                    fmt,
                    ffmpeg_path,
                    bitrate=self.config.bitrate,
                    normalize=normalize_audio,
                )
                if target_file != produced:
                    if produced == planned_path:
                        target_file.replace(produced)
                    else:
                        produced = target_file

            if enrich_musicbrainz:
                enricher = self._metadata_enricher or PicardMetadataEnricher()
                enriched = enricher.enrich(track)
                if enriched.matched:
                    track = enriched.track

            cover_bytes = self._cover_fetcher(track.cover_url) if self.config.embed_cover else None
            lyrics = (
                self._lyrics_fetcher(track)
                if (self.config.embed_lyrics or save_lrc)
                else None
            )
            self._tag_embedder(
                produced,
                track,
                cover_bytes=cover_bytes if self.config.embed_cover else None,
                lyrics=lyrics if self.config.embed_lyrics else None,
            )
            if save_lrc and lyrics:
                produced.with_suffix(".lrc").write_text(lyrics, encoding="utf-8")

            if deduplicate:
                self.dedup_index.record(track, fmt, produced)

            logger.info(
                "Track processed",
                extra={
                    "provider": adapter.name,
                    "track_id": track.id,
                    "attempts": attempts,
                    "output_path": str(produced),
                },
            )
            return TrackPipelineResult(
                track_id=track.id,
                title=track.title,
                provider=adapter.name,
                status="completed",
                output_path=str(produced),
                fingerprint=fp,
                attempts=attempts,
            )
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "Track failed",
                extra={"provider": adapter.name, "track_id": track.id, "error": str(exc)},
            )
            return TrackPipelineResult(
                track_id=track.id,
                title=track.title,
                provider=adapter.name,
                status="failed",
                fingerprint=fp,
                error=str(exc),
            )

    def run(
        self,
        tracks: list[TrackMetadata],
        *,
        fmt: Optional[AudioFormat] = None,
        output_dir: Path,
        mode: Optional[ProviderMode] = None,
        dry_run: bool = False,
        max_concurrency: Optional[int] = None,
        deduplicate: Optional[bool] = None,
        save_lrc: Optional[bool] = None,
        normalize_audio: Optional[bool] = None,
        enrich_musicbrainz: Optional[bool] = None,
    ) -> PipelineSummary:
        """Process a batch of tracks concurrently through the normalized pipeline."""
        target_fmt = fmt or self.config.default_format
        workers = max(1, max_concurrency if max_concurrency is not None else self.config.max_concurrency)
        do_dedup = self.config.deduplicate if deduplicate is None else deduplicate
        do_lrc = self.config.save_lrc_file if save_lrc is None else save_lrc
        do_norm = self.config.normalize_audio if normalize_audio is None else normalize_audio
        do_enrich = (
            self.config.enrich_musicbrainz if enrich_musicbrainz is None else enrich_musicbrainz
        )
        ffmpeg_path, _ = (None, "dry_run") if dry_run else self._ffmpeg_resolver()

        results: list[TrackPipelineResult] = []
        if workers == 1 or len(tracks) <= 1 or dry_run:
            for track in tracks:
                results.append(
                    self._process_one(
                        track,
                        fmt=target_fmt,
                        output_dir=output_dir,
                        mode=mode,
                        dry_run=dry_run,
                        deduplicate=do_dedup,
                        save_lrc=do_lrc,
                        normalize_audio=do_norm,
                        enrich_musicbrainz=do_enrich,
                        ffmpeg_path=ffmpeg_path,
                    )
                )
        else:
            with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="nd-pipeline") as pool:
                future_map = {
                    pool.submit(
                        self._process_one,
                        track,
                        fmt=target_fmt,
                        output_dir=output_dir,
                        mode=mode,
                        dry_run=False,
                        deduplicate=do_dedup,
                        save_lrc=do_lrc,
                        normalize_audio=do_norm,
                        enrich_musicbrainz=do_enrich,
                        ffmpeg_path=ffmpeg_path,
                    ): idx
                    for idx, track in enumerate(tracks)
                }
                ordered: list[tuple[int, TrackPipelineResult]] = []
                for future in as_completed(future_map):
                    ordered.append((future_map[future], future.result()))
                ordered.sort(key=lambda item: item[0])
                results = [item[1] for item in ordered]

        return PipelineSummary(
            dry_run=dry_run,
            total=len(tracks),
            completed=sum(1 for r in results if r.status == "completed"),
            skipped_duplicates=sum(1 for r in results if r.status == "skipped_duplicate"),
            failed=sum(1 for r in results if r.status == "failed"),
            results=results,
        )
