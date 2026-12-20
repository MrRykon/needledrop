"""Normalized FFmpeg format converter supporting FLAC, ALAC, WAV, MP3, AAC, M4A, and OPUS."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any, Callable

from needledrop.models import AudioFormat


def container_extension(fmt: AudioFormat) -> str:
    """Return the canonical container file extension for an AudioFormat."""
    if fmt in {AudioFormat.alac, AudioFormat.aac, AudioFormat.m4a}:
        return ".m4a"
    return f".{fmt.value}"


def build_ffmpeg_args(
    input_path: Path,
    output_path: Path,
    fmt: AudioFormat,
    *,
    bitrate: str = "auto",
    normalize: bool = False,
) -> list[str]:
    """Build deterministic FFmpeg CLI arguments for transcoding and optional loudness normalization."""
    args = ["-y", "-i", str(input_path)]
    if normalize:
        args += ["-af", "loudnorm=I=-14:TP=-1.5:LRA=11"]

    effective_br = bitrate if bitrate and bitrate != "auto" else None
    if fmt == AudioFormat.flac:
        args += ["-c:a", "flac"]
    elif fmt == AudioFormat.alac:
        args += ["-c:a", "alac"]
    elif fmt == AudioFormat.wav:
        args += ["-c:a", "pcm_s16le"]
    elif fmt == AudioFormat.mp3:
        args += ["-c:a", "libmp3lame", "-b:a", effective_br or "320k"]
    elif fmt in {AudioFormat.aac, AudioFormat.m4a}:
        args += ["-c:a", "aac", "-b:a", effective_br or "256k"]
    elif fmt == AudioFormat.opus:
        args += ["-c:a", "libopus", "-b:a", effective_br or "160k"]

    args.append(str(output_path))
    return args


def transcode_audio(
    input_path: Path,
    output_path: Path,
    fmt: AudioFormat,
    ffmpeg_path: str,
    *,
    bitrate: str = "auto",
    normalize: bool = False,
    runner: Callable[..., Any] = subprocess.run,
) -> Path:
    """Transcode ``input_path`` to ``output_path`` using FFmpeg."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ffmpeg_path,
        *build_ffmpeg_args(input_path, output_path, fmt, bitrate=bitrate, normalize=normalize),
    ]
    runner(cmd, check=True, capture_output=True, timeout=180)
    return output_path
