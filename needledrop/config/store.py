"""Centralized configuration and secrets storage with env-var overrides and POSIX 0600 permissions."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path
from typing import Optional

from pydantic import BaseModel, Field

from needledrop.config.paths import AppPaths, get_app_paths
from needledrop.models import AudioFormat, FolderStructure, ProviderConfig, ProviderMode


def _default_providers() -> dict[str, ProviderConfig]:
    return {
        "spotify": ProviderConfig(mode=ProviderMode.metadata_fallback),
        "apple_music": ProviderConfig(mode=ProviderMode.metadata_fallback, storefront="us"),
        "amazon_music": ProviderConfig(mode=ProviderMode.metadata_fallback),
        "multi_provider": ProviderConfig(mode=ProviderMode.metadata_fallback),
    }


class AppConfig(BaseModel):
    """Unified NeedleDrop configuration shared by CLI, API, and desktop app."""

    default_format: AudioFormat = AudioFormat.flac
    bitrate: str = "auto"
    max_concurrency: int = Field(default=3, ge=1, le=8)
    max_retries: int = Field(default=3, ge=1, le=10)
    backoff_base_sec: float = Field(default=0.5, ge=0.0)
    deduplicate: bool = True
    embed_cover: bool = True
    embed_lyrics: bool = True
    save_lrc_file: bool = False
    normalize_audio: bool = False
    enrich_musicbrainz: bool = False
    folder_structure: FolderStructure = FolderStructure.flat
    output_template: str = "{artists} - {title}"
    download_dir: str = ""
    providers: dict[str, ProviderConfig] = Field(default_factory=_default_providers)


class ConfigStore:
    """Read/write AppConfig JSON under the managed XDG config directory."""

    def __init__(self, paths: Optional[AppPaths] = None) -> None:
        self.paths = paths or get_app_paths()

    @property
    def file_path(self) -> Path:
        return self.paths.config_file

    def load(self) -> AppConfig:
        if not self.file_path.exists():
            return AppConfig()
        try:
            data = json.loads(self.file_path.read_text(encoding="utf-8"))
            return AppConfig.model_validate(data)
        except (OSError, ValueError):
            return AppConfig()

    def save(self, config: AppConfig) -> Path:
        self.paths.config_dir.mkdir(parents=True, exist_ok=True)
        self.file_path.write_text(
            json.dumps(config.model_dump(mode="json"), indent=2),
            encoding="utf-8",
        )
        return self.file_path


class SecretsStore:
    """Store provider secrets/tokens safely outside git with env-var precedence.

    Precedence for ``get(provider, key)``:
    1. Environment variable ``NEEDLEDROP_<PROVIDER>_<KEY>`` (uppercased)
    2. ``credentials.json`` inside ``AppPaths.config_dir`` (mode ``0o600`` on POSIX)
    """

    def __init__(self, paths: Optional[AppPaths] = None) -> None:
        self.paths = paths or get_app_paths()

    @property
    def file_path(self) -> Path:
        return self.paths.credentials_file

    @staticmethod
    def env_var_name(provider: str, key: str) -> str:
        clean_provider = provider.strip().upper().replace("-", "_")
        clean_key = key.strip().upper().replace("-", "_")
        return f"NEEDLEDROP_{clean_provider}_{clean_key}"

    def _read_all(self) -> dict[str, dict[str, str]]:
        if not self.file_path.exists():
            return {}
        try:
            raw = json.loads(self.file_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return {
                    str(k): {str(sk): str(sv) for sk, sv in v.items()}
                    for k, v in raw.items()
                    if isinstance(v, dict)
                }
        except (OSError, ValueError):
            pass
        return {}

    def _write_all(self, data: dict[str, dict[str, str]]) -> None:
        self.paths.config_dir.mkdir(parents=True, exist_ok=True)
        tmp_path = self.file_path.with_suffix(".tmp")
        tmp_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        if os.name == "posix":
            os.chmod(tmp_path, stat.S_IRUSR | stat.S_IWUSR)
        tmp_path.replace(self.file_path)
        if os.name == "posix":
            os.chmod(self.file_path, stat.S_IRUSR | stat.S_IWUSR)

    def get(self, provider: str, key: str) -> Optional[str]:
        env_val = os.environ.get(self.env_var_name(provider, key))
        if env_val:
            return env_val
        stored = self._read_all()
        val = stored.get(provider, {}).get(key)
        return val if val else None

    def set(self, provider: str, key: str, value: str) -> None:
        stored = self._read_all()
        stored.setdefault(provider, {})[key] = value
        self._write_all(stored)

    def delete(self, provider: str, key: str) -> bool:
        stored = self._read_all()
        bucket = stored.get(provider)
        if not bucket or key not in bucket:
            return False
        del bucket[key]
        if not bucket:
            del stored[provider]
        self._write_all(stored)
        return True

    def redacted_summary(self) -> dict[str, list[str]]:
        """Return configured key names per provider without exposing any secret values."""
        stored = self._read_all()
        return {provider: sorted(keys.keys()) for provider, keys in sorted(stored.items())}
