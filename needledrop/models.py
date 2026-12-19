"""Pydantic v2 data models for the NeedleDrop API and download engine."""

from enum import Enum
from typing import Literal, Optional

from pydantic import BaseModel, Field


class SourceType(str, Enum):
    """Detected media source type for a URL or query."""

    spotify_track = "spotify_track"
    spotify_album = "spotify_album"
    spotify_playlist = "spotify_playlist"
    spotify_artist = "spotify_artist"
    youtube_video = "youtube_video"
    youtube_playlist = "youtube_playlist"
    search = "search"


class AudioFormat(str, Enum):
    """Supported output audio container/codec formats."""

    flac = "flac"
    wav = "wav"
    opus = "opus"
    m4a = "m4a"
    mp3 = "mp3"


class TrackMetadata(BaseModel):
    """Normalized track metadata preserved throughout conversion and tagging."""

    id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    artists: list[str] = Field(default_factory=list)
    album: str = ""
    year: Optional[int] = Field(default=None, ge=1900, le=2100)
    track_number: Optional[int] = Field(default=None, ge=1)
    genre: str = ""
    duration_sec: Optional[int] = Field(default=None, ge=0)
    cover_url: Optional[str] = None
    source: SourceType = SourceType.search
    source_url: str = ""
    isrc: Optional[str] = None
    lyrics_available: bool = False


class InspectRequest(BaseModel):
    """Request payload for inspecting a Spotify or YouTube link."""

    url: str = Field(..., min_length=1, description="Spotify/YouTube URL or search query")


class InspectResponse(BaseModel):
    """Normalized inspection result returned to the web UI."""

    source: SourceType
    collection_title: Optional[str] = None
    tracks: list[TrackMetadata] = Field(default_factory=list)


class DownloadRequest(BaseModel):
    """Request payload for queuing a single or batch download job."""

    tracks: list[TrackMetadata] = Field(..., min_length=1)
    format: AudioFormat = AudioFormat.flac
    bitrate: str = "auto"
    embed_cover: bool = True
    embed_lyrics: bool = True
    output_template: str = "{artists} - {title}"


JobStage = Literal["queued", "fetching", "converting", "tagging", "completed", "error"]


class JobStatus(BaseModel):
    """Live progress snapshot for a download job."""

    job_id: str
    status: JobStage = "queued"
    progress: int = Field(default=0, ge=0, le=100)
    current_track: str = ""
    completed_tracks: int = Field(default=0, ge=0)
    total_tracks: int = Field(default=0, ge=0)
    output_filename: Optional[str] = None
    file_size_bytes: Optional[int] = None
    error: Optional[str] = None


class UserSettings(BaseModel):
    """Persisted user preferences for NeedleDrop."""

    default_format: AudioFormat = AudioFormat.flac
    bitrate: str = "auto"
    embed_cover: bool = True
    embed_lyrics: bool = True
    output_template: str = "{artists} - {title}"
