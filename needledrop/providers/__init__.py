"""Decoupled provider adapters for Spotify, Apple Music, Amazon Music, and multi-provider sources."""

from needledrop.providers.amazon_music import (
    AmazonMusicAdapter,
    parse_amazon_music_url,
    parse_amz_xml,
)
from needledrop.providers.apple_music import AppleMusicAdapter, parse_apple_music_url
from needledrop.providers.base import (
    ProviderAdapter,
    ProviderAuthError,
    ProviderDependencyError,
    ProviderError,
    ProviderRateLimitError,
)
from needledrop.providers.multi_provider import MultiProviderAdapter
from needledrop.providers.registry import ProviderRegistry, create_default_registry
from needledrop.providers.spotify import SpotifyAdapter

__all__ = [
    "AmazonMusicAdapter",
    "AppleMusicAdapter",
    "MultiProviderAdapter",
    "ProviderAdapter",
    "ProviderAuthError",
    "ProviderDependencyError",
    "ProviderError",
    "ProviderRateLimitError",
    "ProviderRegistry",
    "SpotifyAdapter",
    "create_default_registry",
    "parse_amazon_music_url",
    "parse_amz_xml",
    "parse_apple_music_url",
]
