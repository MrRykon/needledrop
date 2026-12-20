"""Normalized download, retry, dedup, transcoding, and playlist conversion pipeline."""

from needledrop.pipeline.backoff import retry_with_backoff
from needledrop.pipeline.converter import build_ffmpeg_args, container_extension, transcode_audio
from needledrop.pipeline.dedup import DeduplicationIndex, track_fingerprint
from needledrop.pipeline.playlist import (
    MatchedTrack,
    PlaylistConversionReport,
    PlaylistConverter,
    export_playlist,
    parse_playlist_file,
)
from needledrop.pipeline.runner import PipelineRunner

__all__ = [
    "DeduplicationIndex",
    "MatchedTrack",
    "PipelineRunner",
    "PlaylistConversionReport",
    "PlaylistConverter",
    "build_ffmpeg_args",
    "container_extension",
    "export_playlist",
    "parse_playlist_file",
    "retry_with_backoff",
    "track_fingerprint",
    "transcode_audio",
]
