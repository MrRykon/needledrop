"""MusicBrainz Picard-compatible metadata enrichment and launcher utilities."""

from needledrop.metadata.picard import (
    COVER_ART_ARCHIVE_URL,
    MUSICBRAINZ_WS_RECORDING_URL,
    PICARD_USER_AGENT,
    PicardMetadataEnricher,
    find_picard_binary,
    open_in_picard,
)

__all__ = [
    "COVER_ART_ARCHIVE_URL",
    "MUSICBRAINZ_WS_RECORDING_URL",
    "PICARD_USER_AGENT",
    "PicardMetadataEnricher",
    "find_picard_binary",
    "open_in_picard",
]
