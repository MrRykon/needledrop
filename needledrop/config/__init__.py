"""Centralized XDG-compatible configuration, secrets, and structured logging."""

from needledrop.config.logging_setup import JsonLogFormatter, configure_logging
from needledrop.config.paths import AppPaths, get_app_paths, migrate_legacy_file
from needledrop.config.store import AppConfig, ConfigStore, SecretsStore

__all__ = [
    "AppConfig",
    "AppPaths",
    "ConfigStore",
    "JsonLogFormatter",
    "SecretsStore",
    "configure_logging",
    "get_app_paths",
    "migrate_legacy_file",
]
