"""Common ProviderAdapter interface and typed provider exceptions."""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Optional

from needledrop.models import (
    AudioFormat,
    InspectResponse,
    ProviderCapabilities,
    ProviderMode,
    SourceType,
    TrackMetadata,
)


class ProviderError(RuntimeError):
    """Base error raised by provider adapters."""


class ProviderAuthError(ProviderError):
    """Raised when a requested mode requires credentials, cookies, or a session."""


class ProviderDependencyError(ProviderError):
    """Raised when a required external CLI binary (e.g. gamdl, clamz, rip) is missing."""


class ProviderRateLimitError(ProviderError):
    """Raised on transient rate-limit or throttling responses suitable for backoff retry."""


class ProviderAdapter(ABC):
    """Abstract base interface shared by all NeedleDrop media providers."""

    name: str = "base"

    @abstractmethod
    def capabilities(self) -> ProviderCapabilities:
        """Return static capabilities, supported formats, and auth requirements."""

    @abstractmethod
    def can_handle(self, target: str) -> bool:
        """Return True if this adapter handles the given URL, file path, or query."""

    @abstractmethod
    def classify(self, target: str) -> SourceType:
        """Classify the target into a normalized SourceType."""

    @abstractmethod
    def inspect(
        self,
        target: str,
        *,
        mode: Optional[ProviderMode] = None,
    ) -> InspectResponse:
        """Resolve normalized metadata without downloading audio."""

    @abstractmethod
    def download_track(
        self,
        track: TrackMetadata,
        dest_dir: Path,
        stem: str,
        fmt: AudioFormat,
        *,
        mode: Optional[ProviderMode] = None,
        bitrate: str = "auto",
        ffmpeg_path: Optional[str] = None,
    ) -> Path:
        """Download a single track into ``dest_dir`` and return the resulting audio path."""

    def resolve_mode(self, mode: Optional[ProviderMode] = None) -> ProviderMode:
        """Return the effective mode, falling back to the adapter default if omitted."""
        caps = self.capabilities()
        chosen = mode or caps.default_mode
        if chosen not in caps.supported_modes:
            raise ProviderError(
                f"Provider '{self.name}' does not support mode '{chosen.value}'. "
                f"Supported: {[m.value for m in caps.supported_modes]}"
            )
        return chosen

    def validate_mode(self, mode: ProviderMode) -> list[str]:
        """Return a list of missing prerequisites/warnings for the given mode."""
        if mode not in self.capabilities().supported_modes:
            return [f"Mode '{mode.value}' is not supported by provider '{self.name}'."]
        return []
