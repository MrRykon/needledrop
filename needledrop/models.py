"""Pydantic v2 data models for the NeedleDrop API, desktop bridge, and download engine."""

from enum import Enum, IntEnum
from typing import Literal, Optional

from pydantic import BaseModel, Field


class SourceType(str, Enum):
    """Detected media source type for a URL, purchase descriptor, or query."""

    spotify_track = "spotify_track"
    spotify_album = "spotify_album"
    spotify_playlist = "spotify_playlist"
    spotify_artist = "spotify_artist"
    apple_music_track = "apple_music_track"
    apple_music_album = "apple_music_album"
    apple_music_playlist = "apple_music_playlist"
    amazon_music_track = "amazon_music_track"
    amazon_music_album = "amazon_music_album"
    amazon_music_playlist = "amazon_music_playlist"
    amazon_amz_file = "amazon_amz_file"
    youtube_video = "youtube_video"
    youtube_playlist = "youtube_playlist"
    qobuz = "qobuz"
    tidal = "tidal"
    deezer = "deezer"
    soundcloud = "soundcloud"
    bandcamp = "bandcamp"
    search = "search"


class AudioFormat(str, Enum):
    """Supported output audio container/codec formats."""

    flac = "flac"
    alac = "alac"
    wav = "wav"
    opus = "opus"
    aac = "aac"
    m4a = "m4a"
    mp3 = "mp3"


class ProviderMode(str, Enum):
    """Execution mode for provider adapters."""

    metadata_fallback = "metadata_fallback"
    authenticated_direct = "authenticated_direct"
    external_cli = "external_cli"


class ExitCode(IntEnum):
    """Standardized CLI exit codes."""

    OK = 0
    ERROR = 1
    USAGE_ERROR = 2
    AUTH_REQUIRED = 3
    NETWORK_ERROR = 4
    DEPENDENCY_MISSING = 5
    PARTIAL_FAILURE = 6


class FolderStructure(str, Enum):
    """Library subfolder organization strategy."""

    flat = "flat"
    artist_album = "artist_album"
    artist = "artist"
    album = "album"


class TrackMetadata(BaseModel):
    """Normalized track metadata preserved throughout conversion and tagging."""

    id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    artists: list[str] = Field(default_factory=list)
    album: str = ""
    album_artist: str = ""
    year: Optional[int] = Field(default=None, ge=1900, le=2100)
    track_number: Optional[int] = Field(default=None, ge=1)
    total_tracks: Optional[int] = Field(default=None, ge=1)
    disc_number: Optional[int] = Field(default=None, ge=1)
    total_discs: Optional[int] = Field(default=None, ge=1)
    genre: str = ""
    label: str = ""
    duration_sec: Optional[int] = Field(default=None, ge=0)
    cover_url: Optional[str] = None
    source: SourceType = SourceType.search
    source_url: str = ""
    isrc: Optional[str] = None
    musicbrainz_recording_id: Optional[str] = None
    musicbrainz_album_id: Optional[str] = None
    musicbrainz_artist_id: Optional[str] = None
    musicbrainz_release_group_id: Optional[str] = None
    lyrics_available: bool = False


class InspectRequest(BaseModel):
    """Request payload for inspecting a Spotify or YouTube link."""

    url: str = Field(..., min_length=1, description="Spotify/YouTube URL or search query")


class InspectResponse(BaseModel):
    """Normalized inspection result returned to the web UI."""

    source: SourceType
    collection_title: Optional[str] = None
    tracks: list[TrackMetadata] = Field(default_factory=list)


class BatchInspectRequest(BaseModel):
    """Request payload for inspecting multiple Spotify/YouTube links at once."""

    urls: list[str] = Field(..., min_length=1, max_length=50)


class BatchInspectResponse(BaseModel):
    """Combined results from a batch inspection request."""

    items: list[InspectResponse] = Field(default_factory=list)
    errors: list[dict[str, str]] = Field(default_factory=list)


class DownloadRequest(BaseModel):
    """Request payload for queuing a single or batch download job."""

    tracks: list[TrackMetadata] = Field(..., min_length=1)
    format: AudioFormat = AudioFormat.flac
    bitrate: str = "auto"
    embed_cover: bool = True
    embed_lyrics: bool = True
    save_lrc_file: bool = False
    output_template: str = "{artists} - {title}"
    folder_structure: FolderStructure = FolderStructure.flat
    collection_folder: Optional[str] = None
    concurrent_downloads: int = Field(default=3, ge=1, le=6)
    skip_existing: bool = True
    normalize_audio: bool = False
    enrich_musicbrainz: bool = False


JobStage = Literal[
    "queued", "fetching", "converting", "tagging", "paused", "completed", "cancelled", "error"
]


class JobStatus(BaseModel):
    """Live progress snapshot for a download job."""

    job_id: str
    status: JobStage = "queued"
    progress: int = Field(default=0, ge=0, le=100)
    current_track: str = ""
    completed_tracks: int = Field(default=0, ge=0)
    total_tracks: int = Field(default=0, ge=0)
    failed_tracks: int = Field(default=0, ge=0)
    output_filename: Optional[str] = None
    file_path: Optional[str] = None
    download_dir: Optional[str] = None
    file_size_bytes: Optional[int] = None
    eta_seconds: Optional[int] = Field(default=None, ge=0)
    error: Optional[str] = None


class HistoryEntry(BaseModel):
    """Persisted record of a completed download shown in Library & History."""

    id: str
    title: str
    artists: list[str] = Field(default_factory=list)
    album: str = ""
    format: AudioFormat = AudioFormat.flac
    file_path: str = ""
    output_filename: str = ""
    file_size_bytes: int = 0
    cover_url: Optional[str] = None
    source: SourceType = SourceType.search
    source_url: str = ""
    downloaded_at: str = ""


class LyricsRequest(BaseModel):
    """Request payload for fetching synced or plain lyrics preview."""

    title: str = Field(..., min_length=1)
    artist: str = ""


class LyricsResponse(BaseModel):
    """Lyrics lookup result returned to the UI."""

    lyrics: Optional[str] = None
    synced: bool = False


class EnrichMetadataResponse(BaseModel):
    """Result from MusicBrainz / Picard-standard metadata enrichment."""

    track: TrackMetadata
    matched: bool = False
    match_method: Optional[Literal["isrc", "search"]] = None
    score: float = 0.0
    source: str = "musicbrainz"


class AudioTagsResponse(BaseModel):
    """Embedded metadata tags and technical audio properties read from disk."""

    title: str = ""
    artists: list[str] = Field(default_factory=list)
    album: str = ""
    album_artist: str = ""
    year: Optional[int] = None
    track_number: Optional[int] = None
    total_tracks: Optional[int] = None
    disc_number: Optional[int] = None
    total_discs: Optional[int] = None
    genre: str = ""
    label: str = ""
    isrc: Optional[str] = None
    musicbrainz_recording_id: Optional[str] = None
    musicbrainz_album_id: Optional[str] = None
    musicbrainz_artist_id: Optional[str] = None
    musicbrainz_release_group_id: Optional[str] = None
    has_cover: bool = False
    has_lyrics: bool = False
    lyrics_preview: Optional[str] = None
    format: str = ""
    sample_rate: Optional[int] = None
    channels: Optional[int] = None
    bits_per_sample: Optional[int] = None
    bitrate_kbps: Optional[int] = None
    duration_sec: Optional[float] = None
    file_size_bytes: int = 0
    file_path: str = ""


class UserSettings(BaseModel):
    """Persisted user preferences for NeedleDrop."""

    default_format: AudioFormat = AudioFormat.flac
    bitrate: str = "auto"
    embed_cover: bool = True
    embed_lyrics: bool = True
    save_lrc_file: bool = False
    output_template: str = "{artists} - {title}"
    folder_structure: FolderStructure = FolderStructure.artist_album
    concurrent_downloads: int = Field(default=3, ge=1, le=6)
    skip_existing: bool = True
    normalize_audio: bool = False
    enrich_musicbrainz: bool = False
    download_dir: str = ""
    setup_completed: bool = False


class ProviderCapabilities(BaseModel):
    """Declared capabilities and authentication requirements for a provider adapter."""

    name: str
    display_name: str
    supported_modes: list[ProviderMode]
    default_mode: ProviderMode
    requires_auth_for_direct: bool = False
    requires_purchase_for_amz: bool = False
    works_with_public_links: bool = True
    supported_formats: list[AudioFormat]
    external_tools: list[str] = Field(default_factory=list)
    notes: str = ""


class ProviderConfig(BaseModel):
    """Per-provider configuration stored in centralized config."""

    mode: ProviderMode = ProviderMode.metadata_fallback
    external_binary: Optional[str] = None
    storefront: str = "us"


class TrackPipelineResult(BaseModel):
    """Outcome for a single track processed through the normalized pipeline."""

    track_id: str
    title: str
    provider: str
    status: Literal["completed", "skipped_duplicate", "dry_run", "failed"]
    output_path: Optional[str] = None
    fingerprint: str = ""
    attempts: int = 1
    error: Optional[str] = None


class PipelineSummary(BaseModel):
    """Aggregate summary returned after running the normalized pipeline."""

    dry_run: bool = False
    total: int = 0
    completed: int = 0
    skipped_duplicates: int = 0
    failed: int = 0
    results: list[TrackPipelineResult] = Field(default_factory=list)


FolderAction = Literal["copy", "move"]


class LibraryTrackItem(BaseModel):
    """Scanned audio track living inside the user's music library folder."""

    rel_path: str
    folder: str = ""
    filename: str
    title: str = ""
    artists: list[str] = Field(default_factory=list)
    album: str = ""
    genre: str = ""
    year: Optional[int] = None
    format: str = ""
    file_size_bytes: int = 0
    duration_sec: Optional[float] = None


class FolderRule(BaseModel):
    """Smart folder / playlist rule defining how tracks are copied or moved."""

    id: str
    name: str
    relative_path: str
    action: FolderAction = "copy"
    auto_apply: bool = True
    genres: list[str] = Field(default_factory=list)
    artists: list[str] = Field(default_factory=list)
    albums: list[str] = Field(default_factory=list)
    year: Optional[int] = None
    formats: list[str] = Field(default_factory=list)
    created_at: str = ""


class LibraryFolderInfo(BaseModel):
    """Summary of a subfolder inside the user's music library."""

    name: str
    relative_path: str
    track_count: int = 0
    rule: Optional[FolderRule] = None


class FolderLibraryResponse(BaseModel):
    """Complete snapshot of folders, tracks, rules, and filter suggestions."""

    base_dir: str
    folders: list[LibraryFolderInfo] = Field(default_factory=list)
    tracks: list[LibraryTrackItem] = Field(default_factory=list)
    rules: list[FolderRule] = Field(default_factory=list)
    available_genres: list[str] = Field(default_factory=list)
    available_artists: list[str] = Field(default_factory=list)
    available_albums: list[str] = Field(default_factory=list)


class CreateFolderRequest(BaseModel):
    """Request payload to create a folder and optionally populate it or save a rule."""

    name: str = Field(..., min_length=1)
    parent_folder: str = ""
    action: FolderAction = "copy"
    auto_apply: bool = False
    apply_to_existing: bool = True
    genres: list[str] = Field(default_factory=list)
    artists: list[str] = Field(default_factory=list)
    albums: list[str] = Field(default_factory=list)
    year: Optional[int] = None
    formats: list[str] = Field(default_factory=list)
    selected_tracks: list[str] = Field(default_factory=list)


class TransferTracksRequest(BaseModel):
    """Request payload to move or duplicate tracks into a target folder."""

    source_paths: list[str] = Field(..., min_length=1)
    target_folder: str = ""
    action: FolderAction = "move"


class OrganizeLibraryRequest(BaseModel):
    """Request payload to bulk-organize library tracks into metadata subfolders."""

    mode: Literal["artist_album", "artist", "album", "genre"] = "artist_album"
    action: FolderAction = "move"
    only_root: bool = True


class FolderOperationResponse(BaseModel):
    """Result summary for folder creation, transfer, sync, or organization."""

    folder: str
    action: FolderAction
    processed: int = 0
    skipped: int = 0
    affected_paths: list[str] = Field(default_factory=list)
    rule: Optional[FolderRule] = None


class DuplicateTrackItem(BaseModel):
    """One file occurrence inside a detected duplicate group."""

    rel_path: str
    folder: str = ""
    filename: str
    format: str = ""
    file_size_bytes: int = 0
    bitrate_kbps: Optional[int] = None


class DuplicateGroup(BaseModel):
    """Tracks sharing the same normalized primary artist and title."""

    key: str
    title: str
    artist: str
    same_folder: bool = False
    reclaimable_bytes: int = 0
    items: list[DuplicateTrackItem] = Field(default_factory=list)


class DuplicatesScanResponse(BaseModel):
    """Result of scanning the active library folder for duplicate tracks."""

    root_dir: str
    groups: list[DuplicateGroup] = Field(default_factory=list)
    total_duplicate_files: int = 0
    reclaimable_bytes: int = 0


class DeleteTracksRequest(BaseModel):
    """Request payload to safely delete selected audio files inside the active library."""

    source_paths: list[str] = Field(..., min_length=1)


class CacheMaintenanceResponse(BaseModel):
    """Status or cleanup report for temporary NeedleDrop cache folders."""

    cache_bytes: int = 0
    cache_files: int = 0
    freed_bytes: int = 0
    removed_files: int = 0
    locations: list[str] = Field(default_factory=list)


class UpdateFileTagsRequest(BaseModel):
    """Request payload to edit embedded tags directly on a library audio file."""

    rel_path: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    artists: list[str] = Field(default_factory=list)
    album: str = ""
    album_artist: str = ""
    year: Optional[int] = Field(default=None, ge=1900, le=2100)
    track_number: Optional[int] = Field(default=None, ge=1)
    total_tracks: Optional[int] = Field(default=None, ge=1)
    genre: str = ""
    label: str = ""
    isrc: Optional[str] = None
    cover_url: Optional[str] = None
    musicbrainz_recording_id: Optional[str] = None
    musicbrainz_album_id: Optional[str] = None
    musicbrainz_artist_id: Optional[str] = None
    musicbrainz_release_group_id: Optional[str] = None


class ConvertTracksRequest(BaseModel):
    """Request payload to transcode selected library tracks via bundled FFmpeg."""

    source_paths: list[str] = Field(..., min_length=1)
    target_format: AudioFormat = AudioFormat.mp3
    bitrate: str = "auto"
    normalize_audio: bool = False
    keep_originals: bool = True
    output_folder: str = ""


class ConvertTracksResponse(BaseModel):
    """Result summary for local batch format conversion."""

    converted: int = 0
    skipped: int = 0
    failed: int = 0
    target_format: AudioFormat
    output_paths: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


class RenameFolderRequest(BaseModel):
    """Request payload to rename a subfolder inside the active library."""

    folder: str = Field(..., min_length=1)
    new_name: str = Field(..., min_length=1)


class DeleteFolderRequest(BaseModel):
    """Request payload to delete an empty subfolder inside the active library."""

    folder: str = Field(..., min_length=1)


class StemEngineStatus(BaseModel):
    """Availability and install state for Stem Studio engines."""

    fast_dsp_available: bool = False
    ai_engine_installed: bool = False
    ai_engine_download_gb: float = 2.0
    accelerator: Literal["cuda", "mps", "cpu"] = "cpu"
    install_status: Literal["idle", "installing", "installed", "error"] = "idle"
    install_message: str = ""
    models: list[str] = Field(default_factory=lambda: ["htdemucs", "htdemucs_6s"])


class StemSeparateRequest(BaseModel):
    """Request payload to split a library track or media URL into stems."""

    rel_path: Optional[str] = None
    url: Optional[str] = None
    engine: Literal["auto", "demucs", "fast_dsp"] = "auto"
    stem_count: Literal[4, 6] = 4
    output_format: Literal["wav", "flac", "mp3"] = "wav"


class StemFileInfo(BaseModel):
    """Metadata for a single separated stem file."""

    name: str
    label: str
    rel_path: str
    file_size_bytes: int = 0
    duration_sec: Optional[float] = None


class StemProject(BaseModel):
    """Persisted stem separation project saved inside <library>/Stems/."""

    id: str
    title: str
    artist: str = ""
    source_rel_path: Optional[str] = None
    engine_used: str
    stem_count: int = 4
    output_format: str = "wav"
    folder_rel_path: str
    created_at: str = ""
    stems: list[StemFileInfo] = Field(default_factory=list)


class StemJobStatus(BaseModel):
    """Live status snapshot for a background stem separation job."""

    job_id: str
    status: Literal["queued", "downloading", "separating", "completed", "error"] = "queued"
    progress: int = Field(default=0, ge=0, le=100)
    stage_label: str = ""
    engine_used: str = ""
    project: Optional[StemProject] = None
    error: Optional[str] = None


class StemExportRequest(BaseModel):
    """Request payload to bounce a custom stem mix to WAV, FLAC, or MP3."""

    project_id: str = Field(..., min_length=1)
    gains: dict[str, float] = Field(default_factory=dict)
    preset_name: str = "Custom Mix"
    output_format: Literal["wav", "flac", "mp3"] = "wav"


class StemExportResponse(BaseModel):
    """Result returned after exporting a custom stem mix."""

    rel_path: str
    filename: str
    file_size_bytes: int = 0
    output_format: str = "wav"



