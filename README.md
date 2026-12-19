<div align="center">

<img src="docs/assets/needledrop-banner.jpg" alt="NeedleDrop — Lossless Spotify & YouTube Downloads" width="100%">

<br><br>

<img src="docs/assets/needledrop-icon.png" alt="NeedleDrop App Icon" width="76">

# NeedleDrop

**Drop a Spotify or YouTube link. Keep every bit and every tag.**

*An open-source, standalone desktop & web app for downloading music from Spotify and YouTube without losing audio quality or metadata — with **FFmpeg, spotDL, yt-dlp, and Mutagen bundled right inside**.*

[![License: MIT](https://img.shields.io/badge/License-MIT-d4461d?style=flat-square)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-181715?style=flat-square&logo=python&logoColor=f2efe8)](pyproject.toml)
[![Built on spotDL](https://img.shields.io/badge/Engine-spotDL%20v4-167c3d?style=flat-square&logo=spotify&logoColor=white)](https://github.com/spotdl/spotify-downloader)
[![FFmpeg Bundled](https://img.shields.io/badge/FFmpeg-Bundled-d4461d?style=flat-square)](#download-desktop-app)
[![Metadata: Mutagen](https://img.shields.io/badge/Tags-Cover%20Art%20%2B%20Lyrics%20%2B%20ISRC-181715?style=flat-square)](#metadata-preservation-matrix)

[Download App](#download-desktop-app) · [App Showcase](#app-showcase) · [Features](#features) · [How It Works](#how-it-works) · [Build from Source](#build-or-run-from-source) · [Credits](#credits--upstream)

</div>

---

## Download Desktop App

No Python install. No terminal commands. No hunting down FFmpeg. **Everything is packaged inside the installer** so you can download, install, and launch NeedleDrop like a real desktop app.

| Platform | Installer | Bundled Prerequisites |
| :--- | :--- | :--- |
| **Windows (x64)** | [NeedleDrop-Setup-Windows-x64.exe](https://github.com/MrRykon/needledrop/releases/latest) | Python runtime, `spotDL`, `yt-dlp`, `Mutagen`, `FFmpeg`, Desktop shortcut |
| **macOS** | [NeedleDrop-macOS.dmg](https://github.com/MrRykon/needledrop/releases/latest) | Python runtime, `spotDL`, `yt-dlp`, `Mutagen`, `FFmpeg`, `.app` bundle |
| **Linux (x64)** | [NeedleDrop-Linux-x64](https://github.com/MrRykon/needledrop/releases/latest) | Python runtime, `spotDL`, `yt-dlp`, `Mutagen`, `FFmpeg`, `.desktop` entry |

> Push a version tag (`git tag v0.1.0 && git push origin v0.1.0`) or trigger the **Release Desktop App** GitHub Action to build all three installers automatically in CI.

---

## App Showcase

### Branded Launch Loading Screen
*Matte obsidian startup canvas with animated spinning vinyl grooves, vermilion stylus needle-drop, and live prerequisite verification.*

<div align="center">
  <img src="docs/assets/needledrop-splash.png" alt="NeedleDrop Branded Loading Screen" width="90%">
</div>

### First-Run Installation & Setup Wizard
*Checks all bundled components automatically, lets you pick lossless audio format, Music Library folder, `.lrc` lyrics export, and light/dark theme.*

<div align="center">
  <img src="docs/assets/needledrop-setup.png" alt="NeedleDrop First-Run Setup Wizard" width="90%">
</div>

### Main Studio Workspace
*Universal single & batch drop bar, metadata inspector, inline tag editor, synced lyrics preview, and Library & History view.*

<div align="center">
  <img src="docs/assets/needledrop-ui.png" alt="NeedleDrop Web and Desktop UI" width="100%">
</div>

---

## Features

- **Real Desktop App Window** — Built on `pywebview` with native OS folder picker, file manager reveal, custom vinyl-and-vermilion icon, and zero console window.
- **Zero-Setup Bundled Prerequisites** — Ships with `imageio-ffmpeg` (plus automatic system FFmpeg detection), `spotDL`, `yt-dlp`, `Mutagen`, and `syncedlyrics`.
- **Branded Loading Screen & Setup Wizard** — Smooth animated startup sequence and 3-step first-run onboarding verifying every component live.
- **Single Link & Batch Paste Mode** — Drop a single Spotify/YouTube link or paste dozens of URLs at once (one per line) to queue them together.
- **Zero-Loss Metadata Tagging** — Inspect and edit Title, Artist, Album, Year, Track #, and Genre inline before `Mutagen` writes cover art, `ISRC`, and tags into the file header.
- **Synced Lyrics Preview & Sidecar `.lrc`** — Preview synchronized lyrics right inside the Metadata Inspector and optionally export `.lrc` files beside each track.
- **Library & History + Audio Mini-Player** — Keep a persistent history of downloaded tracks with a docked audio preview player and one-click folder access.
- **Adaptive Light & Dark Studio Themes** — Honors OS preference automatically with a 3-state override (`System` / `Light` / `Dark`) and `Ctrl/Cmd + ,` shortcut.

---

## How It Works

```mermaid
flowchart LR
    A["Spotify or YouTube Link(s)"] --> B["NeedleDrop Desktop App"]
    B --> C{"Source Classifier"}
    C -->|Spotify URL / URI| D["spotDL Metadata Engine"]
    C -->|YouTube / Search| E["yt-dlp Extractor"]
    D --> F["Bundled FFmpeg Transcode"]
    E --> F
    F --> G["Mutagen Tagger<br/>(Art · Tags · ISRC · Lyrics)"]
    G --> H["FLAC / WAV / OPUS / M4A / MP3<br/>+ Library & Mini-Player"]
```

---

## Supported Formats

| Format | Container / Codec | Quality Profile | Best For |
| :--- | :--- | :--- | :--- |
| **`FLAC`** *(default)* | Free Lossless Audio Codec | Lossless, bit-accurate container | Archiving, hi-fi players, Plex/Jellyfin |
| **`WAV`** | Uncompressed PCM | Lossless, zero compression | Audio editing, DAWs, CD burning |
| **`OPUS`** | Ogg Opus | Transparent VBR | Modern streaming, compact libraries |
| **`M4A`** | MP4 / AAC | High-efficiency AAC | Apple Music / iOS / macOS |
| **`MP3`** | MPEG-1 Layer III | Up to 320 kbps CBR/VBR | Universal car & hardware compatibility |

---

## Metadata Preservation Matrix

| Metadata Field | FLAC (Vorbis) | MP3 (ID3v2.4) | M4A (MP4 Atoms) | OPUS (Vorbis) | WAV (ID3v2.4) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Title** | `title` | `TIT2` | `©nam` | `title` | `TIT2` |
| **Artist(s)** | `artist` | `TPE1` | `©ART` | `artist` | `TPE1` |
| **Album** | `album` | `TALB` | `©alb` | `album` | `TALB` |
| **Year / Date** | `date` | `TDRC` | `©day` | `date` | `TDRC` |
| **Track Number** | `tracknumber` | `TRCK` | `trkn` | `tracknumber` | `TRCK` |
| **Genre** | `genre` | `TCON` | `©gen` | `genre` | `TCON` |
| **ISRC** | `isrc` | `TSRC` | `----:ISRC` | `isrc` | `TSRC` |
| **Album Cover Art** | `PICTURE` block | `APIC` (Type 3) | `covr` | `metadata_block_picture` | `APIC` (Type 3) |
| **Lyrics** | `lyrics` | `USLT` | `©lyr` | `lyrics` | `USLT` |

---

## Build or Run from Source

```bash
git clone https://github.com/MrRykon/needledrop.git
cd needledrop

uv venv
source .venv/bin/activate     # Windows: .venv\Scripts\activate
uv pip install -e ".[desktop]"

# Launch as a native desktop window
needledrop-app

# Or launch as a local web UI in your browser
python -m needledrop --open
```

### Build Platform Installers Locally

- **Windows**: `pyinstaller --noconfirm --clean packaging/needledrop.spec` then compile `packaging/windows/needledrop.iss` with Inno Setup 6.
- **macOS**: `./packaging/macos/build_dmg.sh`
- **Linux**: `./packaging/linux/build_appimage.sh`

### Run Tests

```bash
pytest --noconftest tests/test_needledrop.py -v
```

### Upstream `spotdl` CLI

The original `spotdl` CLI remains fully available:

```bash
spotdl download https://open.spotify.com/track/4cOdK2wGLETKBW3PvgPWqT --format flac
```

---

## Project Layout

```text
needledrop/
├── needledrop/                 # Backend, bundled FFmpeg, desktop launcher & API
│   ├── desktop.py              # Native pywebview app + OS folder picker bridge
│   ├── downloader.py           # Classifier, FFmpeg resolver, Mutagen tagger & history
│   ├── models.py               # Pydantic v2 schemas
│   └── server.py               # FastAPI REST/SSE API & static app host
├── web/                        # Studio UI (splash screen, setup wizard, app shell)
├── packaging/
│   ├── generate_brand_assets.py # 4x AA icon & installer bitmap generator
│   ├── icons/                  # needledrop.png & multi-size needledrop.ico
│   ├── windows/                # Inno Setup 6 installer script & branded bitmaps
│   ├── macos/build_dmg.sh      # macOS .dmg packager
│   ├── linux/build_appimage.sh # Linux AppImage / portable bundle packager
│   └── needledrop.spec         # PyInstaller spec bundling all prerequisites
├── .github/workflows/
│   └── release-app.yml         # CI matrix publishing Windows/macOS/Linux installers
├── spotdl/                     # Upstream spotDL engine (MIT)
└── tests/test_needledrop.py
```

---

## Credits & Upstream

NeedleDrop is built directly on **[spotDL/spotify-downloader](https://github.com/spotdl/spotify-downloader)** (MIT License), alongside [yt-dlp](https://github.com/yt-dlp/yt-dlp), [Mutagen](https://github.com/quodlibet/mutagen), [imageio-ffmpeg](https://github.com/imageio/imageio-ffmpeg), [FFmpeg](https://ffmpeg.org/), [FastAPI](https://fastapi.tiangolo.com/), and [pywebview](https://pywebview.flowrl.com/).

Licensed under the **MIT License** — see [LICENSE](LICENSE).
