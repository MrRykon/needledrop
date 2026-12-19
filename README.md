<div align="center">

<img src="docs/assets/needledrop-banner.jpg" alt="NeedleDrop — Lossless Spotify & YouTube Downloads" width="100%">

# NeedleDrop

**Drop a Spotify or YouTube link. Keep every bit and every tag.**

*A calm, open-source, studio-grade web interface for downloading music from Spotify and YouTube without losing audio quality or metadata — powered by [spotDL](https://github.com/spotdl/spotify-downloader).*

[![License: MIT](https://img.shields.io/badge/License-MIT-d4461d?style=flat-square)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-181715?style=flat-square&logo=python&logoColor=f2efe8)](pyproject.toml)
[![Built on spotDL](https://img.shields.io/badge/Engine-spotDL%20v4-167c3d?style=flat-square&logo=spotify&logoColor=white)](https://github.com/spotdl/spotify-downloader)
[![Audio: Lossless](https://img.shields.io/badge/Audio-FLAC%20%7C%20WAV%20%7C%20OPUS-d4461d?style=flat-square)](#supported-formats)
[![Metadata: Mutagen](https://img.shields.io/badge/Tags-Cover%20Art%20%2B%20Lyrics%20%2B%20ISRC-181715?style=flat-square)](#metadata-preservation-matrix)

[Quick Start](#quick-start) · [Pipeline](#how-it-works) · [Formats](#supported-formats) · [UI Showcase](#interface-showcase) · [Credits](#credits--upstream)

</div>

---

## Why NeedleDrop?

Most web downloaders bury your music in pop-ups, crush audio to muddy 128 kbps streams, and strip away album art, track numbers, and lyrics. CLI tools like **spotDL** solve the quality problem brilliantly — yet not everyone wants to memorize flags in a terminal.

**NeedleDrop** bridges that gap:

- **One universal drop bar** — Paste any Spotify track, album, playlist, artist link, YouTube / YouTube Music URL, or plain song title.
- **Zero-loss metadata editing before you download** — Inspect cover art, title, artist, album, year, track number, genre, ISRC, and lyrics availability, and tweak any tag inline (handy for messy YouTube titles).
- **Lossless-first output** — Convert cleanly through **FFmpeg** to `FLAC`, uncompressed `WAV`, transparent `OPUS`, `M4A (AAC)`, or `320 kbps MP3`.
- **Full container tagging via Mutagen** — High-resolution album art, Vorbis/ID3v2.4/MP4 tags, ISRC codes, and synchronized lyrics written straight into the file header.
- **Local-first & tracker-free** — Zero ads, zero accounts, zero external tracking. Runs on your machine in seconds with a clean FastAPI + Vanilla Web UI (no Node build step required).
- **Native light & dark studio themes** — Follows your system preference automatically with a 3-state override (`System` / `Light` / `Dark`) in Settings.

---

## Interface Showcase

> *Warm hi-fi editorial aesthetic: matte obsidian & alabaster surfaces, signal vermilion accents, live source detection, zero clutter.*

<div align="center">
  <img src="docs/assets/needledrop-ui.png" alt="NeedleDrop Web UI — Metadata Inspector and Universal Drop Bar" width="100%">
</div>

---

## How It Works

```mermaid
flowchart LR
    A["Spotify or YouTube Link"] --> B["NeedleDrop Web UI"]
    B --> C{"Source Classifier"}
    C -->|Spotify URL / URI| D["spotDL Metadata Engine"]
    C -->|YouTube / Search| E["yt-dlp Extractor"]
    D --> F["FFmpeg Transcode"]
    E --> F
    F --> G["Mutagen Tagger<br/>(Art · Tags · ISRC · Lyrics)"]
    G --> H["FLAC / WAV / OPUS / M4A / MP3"]
```

1. **Source Match** — NeedleDrop classifies your link instantaneously in the browser and server, fetching normalized metadata from `spotDL` (for Spotify tracks, albums, playlists, and artists) or `yt-dlp` (for YouTube, YouTube Music, and search phrases).
2. **Lossless Conversion** — Audio is extracted from the highest-quality stream and transcoded cleanly via `FFmpeg`. Multi-track albums and playlists are packaged into a single `.zip` archive.
3. **Full Tagging** — `Mutagen` embeds front cover art, artist/album/title/year/track/genre metadata, `ISRC` identifiers, and synchronized lyrics into every file before handing it back to your browser.

---

## Supported Sources

| Source | Tracks | Albums | Playlists | Artists | Search |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Spotify** (`open.spotify.com`, `spotify:...`) | ✅ | ✅ | ✅ | ✅ | — |
| **YouTube** (`youtube.com`, `youtu.be`, Shorts) | ✅ | — | ✅ | — | ✅ |
| **YouTube Music** (`music.youtube.com`) | ✅ | — | ✅ | — | ✅ |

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

Every format receives full tag embedding via `mutagen`:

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

## Quick Start

### Prerequisites

- **Python 3.11+**
- **FFmpeg** installed and available on your `PATH` (for lossless conversion & transcoding)
  - macOS: `brew install ffmpeg`
  - Ubuntu / Debian: `sudo apt install ffmpeg`
  - Windows: `winget install Gyan.FFmpeg`

### 1. Clone & Install

```bash
git clone https://github.com/MrRykon/needledrop.git
cd needledrop

# Recommended with uv
uv venv
source .venv/bin/activate   # On Windows: .venv\Scripts\activate
uv pip install -e .

# Or with standard pip
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
```

### 2. Launch the NeedleDrop Web UI

```bash
python -m needledrop --open
```

Or bind to a custom host/port:

```bash
needledrop --host 0.0.0.0 --port 8080
```

Open `http://127.0.0.1:8000` in your browser. Click **Try Demo Track** at any time to explore the metadata inspector, inline tag editor, and download queue right away.

### 3. Upstream `spotdl` CLI Still Works!

Because NeedleDrop preserves the full `spotdl` engine underneath, you can still use the classic terminal workflow whenever you want:

```bash
spotdl download https://open.spotify.com/track/4cOdK2wGLETKBW3PvgPWqT --format flac
```

### 4. Docker

```bash
docker compose up --build
```

---

## REST & SSE API

NeedleDrop's backend exposes a clean, typed FastAPI API if you want to integrate it into your own scripts or homelab:

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/api/health` | Engine status, `spotDL` version, `FFmpeg` & `yt-dlp` availability |
| `POST` | `/api/inspect` | Inspect a Spotify/YouTube link and return normalized `TrackMetadata` |
| `POST` | `/api/download` | Queue a single or batch lossless download job |
| `GET` | `/api/jobs/{job_id}` | Poll current `JobStatus` snapshot |
| `GET` | `/api/jobs/{job_id}/events` | Stream live progress updates via Server-Sent Events (SSE) |
| `GET` | `/api/files/{job_id}` | Download the finished audio file or batch `.zip` archive |
| `GET` / `POST` | `/api/settings` | Read or persist default format, bitrate, template, and tagging options |

---

## Running Tests

```bash
pytest --noconftest tests/test_needledrop.py -v
```

---

## Project Layout

```text
needledrop/
├── needledrop/            # NeedleDrop FastAPI backend & Mutagen tagging engine
│   ├── __init__.py
│   ├── __main__.py        # CLI launcher (`needledrop` / `python -m needledrop`)
│   ├── downloader.py      # URL classifier, inspector, Mutagen tagger, job manager
│   ├── models.py          # Pydantic v2 schemas
│   └── server.py          # REST/SSE API & static file server
├── web/                   # Zero-build Vanilla HTML/CSS/JS studio UI
│   ├── index.html
│   ├── styles.css
│   ├── app.js
│   └── assets/demo-cover.jpg
├── spotdl/                # Upstream spotDL engine (preserved verbatim)
├── tests/
│   └── test_needledrop.py # Unit & API test suite
├── docs/assets/           # README banner & UI screenshots
└── pyproject.toml
```

---

## Credits & Upstream

NeedleDrop is built directly on top of the incredible **[spotDL/spotify-downloader](https://github.com/spotdl/spotify-downloader)** project (MIT License). All upstream copyright notices and the `spotdl` CLI/package remain intact.

Additional open-source foundations:
- [yt-dlp](https://github.com/yt-dlp/yt-dlp) — YouTube & YouTube Music stream extraction
- [Mutagen](https://github.com/quodlibet/mutagen) — Cross-format lossless audio metadata tagging
- [FFmpeg](https://ffmpeg.org/) — Universal audio conversion
- [FastAPI](https://fastapi.tiangolo.com/) — Async REST & SSE backend

---

## Contributing & License

Contributions, bug reports, and UI polish PRs are warmly welcome! Open an issue or submit a pull request on [GitHub](https://github.com/MrRykon/needledrop).

Licensed under the **MIT License** — see [LICENSE](LICENSE) for details.

> *Please respect artists and copyright law in your jurisdiction. Use NeedleDrop responsibly for personal archival and content you have the right to download.*
