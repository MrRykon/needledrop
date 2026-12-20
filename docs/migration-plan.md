# Plan de Migración por Fases — Arquitectura Multi-Proveedor de `needledrop`

Este documento detalla la evolución de `MrRykon/needledrop` desde un pipeline acoplado a `spotDL` / `yt-dlp` hacia una arquitectura modular basada en **adaptadores desacoplados**, **pipeline de salida normalizado**, **almacenamiento XDG centralizado** y **CLI estructurada**, sin añadir lógica de elusión DRM ni depender de la red en CI.

## Referencias Verificadas

| Dominio | Repositorio | Lenguaje | Enfoque de integración en NeedleDrop |
| :--- | :--- | :--- | :--- |
| **Apple Music** | [`glomatico/gamdl`](https://github.com/glomatico/gamdl) | Python | Delegación explícita en modo `external_cli` (ALAC/AAC con cookies del usuario). |
| **Apple Music** | [`zhaarey/apple-music-downloader`](https://github.com/zhaarey/apple-music-downloader) | Go | Alternativa de delegación `external_cli` para usuarios con suscripción y herramienta instalada localmente. |
| **Amazon Music** | [`Jude-A/lucidadl`](https://github.com/Jude-A/lucidadl) | Python | Delegación `external_cli` para URLs públicas/catálogo Amazon Music. |
| **Amazon Music** | [`ryanlong1004/lucida-flow`](https://github.com/ryanlong1004/lucida-flow) | Python | Alternativa `external_cli` enfocada en Amazon Music. |
| **Amazon Music** | [`wlevine/clamz`](https://github.com/wlevine/clamz) | C | Parser seguro de descriptores XML `.amz` en NeedleDrop + delegación `external_cli` a `clamz` para compras previas. |
| **Multiplataforma** | [`labithiotis/mdl`](https://github.com/labithiotis/mdl) | TypeScript | Alternativa `external_cli` multiproveedor. |
| **Multiplataforma** | [`nathom/streamrip`](https://github.com/nathom/streamrip) | Python | Delegación `external_cli` (`rip`) para Qobuz, Tidal, Deezer y SoundCloud con suscripción del usuario. |

---

## Arquitectura Objetivo

```mermaid
flowchart LR
    CLI["CLI (needledrop) / FastAPI / Desktop"] --> REG["ProviderRegistry"]
    REG --> SP["SpotifyAdapter"]
    REG --> AM["AppleMusicAdapter"]
    REG --> AZ["AmazonMusicAdapter"]
    REG --> MP["MultiProviderAdapter"]
    SP & AM & AZ & MP --> RUN["PipelineRunner<br/>(Paralelismo + Backoff)"]
    RUN --> DEDUP["DeduplicationIndex<br/>(SQLite · SHA-256 / ISRC)"]
    RUN --> CONV["FFmpeg Converter<br/>(FLAC · ALAC · WAV · MP3 · AAC · OPUS)"]
    CONV --> TAG["Mutagen Tagger<br/>(Tags · Cover · ISRC · .lrc)"]
    CFG["XDG ConfigStore / SecretsStore (0600)<br/>+ Logs JSON redactados"] --> REG & RUN
```

---

## Árbol de Carpetas Propuesto

```text
needledrop/
├── needledrop/
│   ├── __init__.py
│   ├── __main__.py                 # CLI unificada (serve, inspect, download, convert-playlist, providers, config)
│   ├── desktop.py                  # Ventana nativa pywebview + bridge OS
│   ├── models.py                   # Pydantic v2: SourceType, AudioFormat, ProviderMode, ExitCode, etc.
│   ├── server.py                   # FastAPI REST/SSE (/api/providers, /api/inspect, /api/jobs, ...)
│   ├── downloader.py               # Pipeline legado compatible + Mutagen + FFmpeg + historial
│   ├── config/
│   │   ├── __init__.py
│   │   ├── paths.py                # AppPaths compatible con XDG (Linux/CachyOS/Arch), macOS y Windows
│   │   ├── store.py                # AppConfig, ConfigStore y SecretsStore (0600 + env vars)
│   │   └── logging_setup.py        # JsonLogFormatter con redacción automática de secretos
│   ├── providers/
│   │   ├── __init__.py
│   │   ├── base.py                 # ProviderAdapter ABC y excepciones tipadas
│   │   ├── registry.py             # ProviderRegistry y create_default_registry()
│   │   ├── spotify.py              # SpotifyAdapter (metadata_fallback / authenticated_direct)
│   │   ├── apple_music.py          # AppleMusicAdapter (iTunes Lookup API / external_cli -> gamdl)
│   │   ├── amazon_music.py         # AmazonMusicAdapter (XML .amz seguro / ASIN / external_cli -> clamz, lucidadl)
│   │   └── multi_provider.py       # MultiProviderAdapter (yt-dlp / external_cli -> streamrip, mdl)
│   └── pipeline/
│       ├── __init__.py
│       ├── backoff.py              # Reintentos exponenciales con jitter
│       ├── dedup.py                # Índice SQLite por hash SHA-256 / ISRC
│       ├── converter.py            # Argumentos FFmpeg para FLAC/ALAC/WAV/MP3/AAC/M4A/OPUS + loudnorm
│       ├── playlist.py             # Import/export .m3u/.json/.txt + matching ISRC / rapidfuzz
│       └── runner.py               # PipelineRunner concurrente con --dry-run
├── docs/
│   └── migration-plan.md           # Este documento
├── web/                            # Interfaz Studio (Web + Desktop)
├── packaging/
│   └── needledrop.spec             # PyInstaller recolectando submódulos de needledrop
└── tests/
    ├── test_needledrop.py          # Pruebas unitarias y API existentes
    └── test_providers_architecture.py # Pruebas offline con mocks para config, adapters, pipeline y CLI
```

---

## Plan de Migración en PRs Pequeños y Revisables

### PR 1 — Modelos base y configuración XDG (`models.py`, `needledrop/config/`)
- **Alcance:** Extender `SourceType` y `AudioFormat` (`alac`, `aac`), añadir `ProviderMode`, `ExitCode`, `ProviderCapabilities`, `AppPaths`, `ConfigStore`, `SecretsStore` (`0o600`) y `JsonLogFormatter`.
- **Migración compatible:** Copiar `~/.needledrop/settings.json` y `history.json` a rutas XDG una sola vez si el destino no existe, manteniendo los globales de módulo (`SETTINGS_FILE`, `HISTORY_FILE`).
- **Criterios de aceptación:** `XDG_CONFIG_HOME`, `XDG_CACHE_HOME` y `XDG_DATA_HOME` respetados; `SecretsStore` nunca imprime valores; logs JSON redactan claves sensibles.

### PR 2 — Interfaz común y adaptador de Spotify (`providers/base.py`, `providers/spotify.py`, `providers/registry.py`)
- **Alcance:** Definir `ProviderAdapter` ABC, excepciones tipadas (`ProviderAuthError`, `ProviderDependencyError`, `ProviderRateLimitError`), `ProviderRegistry` y `SpotifyAdapter` con hooks inyectables para pruebas.
- **Criterios de aceptación:** Las URLs y URIs `spotify:` se resuelven y testean sin red; `authenticated_direct` exige credenciales configuradas.

### PR 3 — Adaptadores de Apple Music y Amazon Music (`providers/apple_music.py`, `providers/amazon_music.py`)
- **Alcance:** Implementar parser de URLs Apple Music + iTunes Lookup API (`metadata_fallback`) + delegación `external_cli` (`gamdl` / `apple-music-downloader`). Implementar parser XML `.amz` seguro (rechazando `DOCTYPE`/`ENTITY`) + URLs ASIN + delegación `external_cli` (`clamz`, `lucidadl`, `lucida-flow`).
- **Criterios de aceptación:** Pruebas offline con respuestas mockeadas y archivos `.amz` de muestra; errores claros (`ProviderDependencyError`, `ProviderAuthError`) si faltan binarios o cookies.

### PR 4 — Adaptador Multi-Proveedor (`providers/multi_provider.py`)
- **Alcance:** Unificar YouTube/YT Music, SoundCloud, Bandcamp, Qobuz, Tidal, Deezer y búsquedas planas con delegación `external_cli` hacia `rip` (`streamrip`) o `mdl`.
- **Criterios de aceptación:** Clasificación correcta de cada plataforma; validación explícita de token para Qobuz/Tidal/Deezer en modo directo.

### PR 5 — Pipeline de salida normalizado y conversor de playlists (`needledrop/pipeline/`)
- **Alcance:** Añadir `retry_with_backoff`, `DeduplicationIndex` (SQLite por ISRC/hash SHA-256), `converter.py` (FLAC/ALAC/WAV/MP3/AAC/M4A/OPUS + `loudnorm`), `PlaylistConverter` (`.m3u`/`.json`/`.txt` + ISRC/`rapidfuzz`) y `PipelineRunner` concurrente con `--dry-run`.
- **Criterios de aceptación:** Pruebas de concurrencia con mocks, recuperación ante fallos transitorios, omisión de duplicados y conversión de playlists determinista.

### PR 6 — Integración en CLI, FastAPI (`/api/providers`), PyInstaller y documentación
- **Alcance:** Actualizar `needledrop/__main__.py` manteniendo `needledrop --port --open` retrocompatible, añadir subcomandos (`inspect`, `download`, `convert-playlist`, `providers`, `config`), exponer `GET /api/providers`, actualizar `packaging/needledrop.spec` y documentar en `README.md`.
- **Criterios de aceptación:** `pytest tests/test_needledrop.py tests/test_providers_architecture.py -v` en verde sin acceso a red y `needledrop providers --json` retornando código de salida `0`.
