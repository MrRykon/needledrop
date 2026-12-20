"""Provider registry resolving URLs, purchase files, and queries to decoupled adapters."""

from __future__ import annotations

from typing import Optional

from needledrop.config.store import AppConfig, SecretsStore
from needledrop.models import ProviderCapabilities, SourceType
from needledrop.providers.amazon_music import AmazonMusicAdapter
from needledrop.providers.apple_music import AppleMusicAdapter
from needledrop.providers.base import ProviderAdapter, ProviderError
from needledrop.providers.multi_provider import MultiProviderAdapter
from needledrop.providers.spotify import SpotifyAdapter

_SOURCE_TO_PROVIDER: dict[SourceType, str] = {
    SourceType.spotify_track: "spotify",
    SourceType.spotify_album: "spotify",
    SourceType.spotify_playlist: "spotify",
    SourceType.spotify_artist: "spotify",
    SourceType.apple_music_track: "apple_music",
    SourceType.apple_music_album: "apple_music",
    SourceType.apple_music_playlist: "apple_music",
    SourceType.amazon_music_track: "amazon_music",
    SourceType.amazon_music_album: "amazon_music",
    SourceType.amazon_music_playlist: "amazon_music",
    SourceType.amazon_amz_file: "amazon_music",
    SourceType.youtube_video: "multi_provider",
    SourceType.youtube_playlist: "multi_provider",
    SourceType.qobuz: "multi_provider",
    SourceType.tidal: "multi_provider",
    SourceType.deezer: "multi_provider",
    SourceType.soundcloud: "multi_provider",
    SourceType.bandcamp: "multi_provider",
    SourceType.search: "multi_provider",
}


class ProviderRegistry:
    """Ordered registry of ProviderAdapter instances."""

    def __init__(self) -> None:
        self._adapters: list[ProviderAdapter] = []
        self._by_name: dict[str, ProviderAdapter] = {}

    def register(self, adapter: ProviderAdapter) -> None:
        if adapter.name in self._by_name:
            self._adapters = [a for a in self._adapters if a.name != adapter.name]
        self._adapters.append(adapter)
        self._by_name[adapter.name] = adapter

    def get(self, name: str) -> ProviderAdapter:
        adapter = self._by_name.get(name)
        if adapter is None:
            raise ProviderError(f"Unknown provider '{name}'.")
        return adapter

    def all(self) -> list[ProviderAdapter]:
        return list(self._adapters)

    def list_capabilities(self) -> list[ProviderCapabilities]:
        return [adapter.capabilities() for adapter in self._adapters]

    def resolve(self, target: str) -> ProviderAdapter:
        for adapter in self._adapters:
            if adapter.can_handle(target):
                return adapter
        raise ProviderError(f"No provider adapter can handle target: {target}")

    def resolve_for_source(self, source: SourceType) -> ProviderAdapter:
        provider_name = _SOURCE_TO_PROVIDER.get(source, "multi_provider")
        if provider_name in self._by_name:
            return self._by_name[provider_name]
        if "multi_provider" in self._by_name:
            return self._by_name["multi_provider"]
        raise ProviderError(f"No provider adapter registered for source '{source.value}'.")


def create_default_registry(
    config: Optional[AppConfig] = None,
    secrets: Optional[SecretsStore] = None,
) -> ProviderRegistry:
    """Build the default registry with specific adapters ordered ahead of multi_provider."""
    shared_secrets = secrets or SecretsStore()
    apple_storefront = "us"
    if config and "apple_music" in config.providers:
        apple_storefront = config.providers["apple_music"].storefront or "us"

    registry = ProviderRegistry()
    registry.register(SpotifyAdapter(secrets=shared_secrets))
    registry.register(AppleMusicAdapter(secrets=shared_secrets, storefront=apple_storefront))
    registry.register(AmazonMusicAdapter(secrets=shared_secrets))
    registry.register(MultiProviderAdapter(secrets=shared_secrets))
    return registry
