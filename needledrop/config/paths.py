"""Cross-platform XDG/OS-compliant directory resolution for NeedleDrop."""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from pathlib import Path

from platformdirs import PlatformDirs


@dataclass(frozen=True)
class AppPaths:
    """Centralized filesystem locations for NeedleDrop config, cache, data, and logs."""

    config_dir: Path
    cache_dir: Path
    data_dir: Path
    log_dir: Path

    @property
    def settings_file(self) -> Path:
        return self.config_dir / "settings.json"

    @property
    def config_file(self) -> Path:
        return self.config_dir / "config.json"

    @property
    def credentials_file(self) -> Path:
        return self.config_dir / "credentials.json"

    @property
    def dedup_db_file(self) -> Path:
        return self.cache_dir / "dedup.sqlite3"

    @property
    def history_file(self) -> Path:
        return self.data_dir / "history.json"

    def ensure_dirs(self) -> AppPaths:
        """Create all managed directories if they do not exist."""
        for directory in (self.config_dir, self.cache_dir, self.data_dir, self.log_dir):
            directory.mkdir(parents=True, exist_ok=True)
        return self

    def as_dict(self) -> dict[str, str]:
        """Return all resolved paths as strings for CLI/diagnostics output."""
        return {
            "config_dir": str(self.config_dir),
            "cache_dir": str(self.cache_dir),
            "data_dir": str(self.data_dir),
            "log_dir": str(self.log_dir),
            "settings_file": str(self.settings_file),
            "config_file": str(self.config_file),
            "credentials_file": str(self.credentials_file),
            "dedup_db_file": str(self.dedup_db_file),
            "history_file": str(self.history_file),
        }


def get_app_paths() -> AppPaths:
    """Resolve NeedleDrop directories respecting XDG env vars and OS conventions.

    Explicit overrides: ``NEEDLEDROP_CONFIG_DIR``, ``NEEDLEDROP_CACHE_DIR``,
    and ``NEEDLEDROP_DATA_DIR``.
    """
    dirs = PlatformDirs(appname="needledrop", appauthor=False)
    config_dir = Path(os.environ.get("NEEDLEDROP_CONFIG_DIR") or dirs.user_config_dir).expanduser()
    cache_dir = Path(os.environ.get("NEEDLEDROP_CACHE_DIR") or dirs.user_cache_dir).expanduser()
    data_dir = Path(os.environ.get("NEEDLEDROP_DATA_DIR") or dirs.user_data_dir).expanduser()
    log_dir = Path(os.environ.get("NEEDLEDROP_LOG_DIR") or (data_dir / "logs")).expanduser()
    return AppPaths(
        config_dir=config_dir,
        cache_dir=cache_dir,
        data_dir=data_dir,
        log_dir=log_dir,
    )


def migrate_legacy_file(legacy_path: Path, target_path: Path) -> bool:
    """Copy a legacy ``~/.needledrop`` file into its XDG location once if absent."""
    if not legacy_path.exists() or target_path.exists():
        return False
    try:
        target_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(legacy_path, target_path)
        return True
    except OSError:
        return False
