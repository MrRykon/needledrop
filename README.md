<div align="center">

<img src="docs/assets/needledrop-banner.jpg" alt="NeedleDrop — Multi-Provider Lossless Audio & Picard Metadata Studio" width="100%">

<br><br>

<img src="docs/assets/needledrop-icon.png" alt="NeedleDrop App Icon" width="76">

# NeedleDrop

**Drop a link. Keep every bit and every tag.**

*An open-source, privacy-first desktop & web studio for multi-provider lossless downloads (Spotify, Apple Music, Amazon Music, YouTube & more) with **MusicBrainz Picard-compatible metadata**, synced lyrics, and **FFmpeg, spotDL, yt-dlp, and Mutagen bundled right inside**.*

[![License: MIT](https://img.shields.io/badge/License-MIT-d4461d?style=flat-square)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-181715?style=flat-square&logo=python&logoColor=f2efe8)](pyproject.toml)
[![Multi-Provider](https://img.shields.io/badge/Providers-Spotify%20%C2%B7%20Apple%20%C2%B7%20Amazon%20%C2%B7%20YT%20%2B-167c3d?style=flat-square)](#multi-provider-support--auth-matrix)
[![Picard Tags](https://img.shields.io/badge/Metadata-Picard%20Compatible-181715?style=flat-square)](#metadata-preservation-matrix-picard-compatible)
[![FFmpeg Bundled](https://img.shields.io/badge/FFmpeg-Bundled-d4461d?style=flat-square)](#download-desktop-app)
[![Privacy-First](https://img.shields.io/badge/Privacy-Zero%20Telemetry-2e6f40?style=flat-square)](#security--privacy)

[Download App](#download-desktop-app) · [App Showcase](#app-showcase) · [Features](#features) · [How It Works](#how-it-works) · [Providers](#multi-provider-support--auth-matrix) · [Metadata](#metadata-preservation-matrix-picard-compatible) · [Security](#security--privacy) · [CLI](#configuration-secrets--cli) · [Build](#build-or-run-from-source) · [Credits](#credits--upstream)

</div>

---

## Download Desktop App

No Python install. No terminal commands. No hunting down FFmpeg. **Everything is packaged inside the installer** so you can download, install, and launch NeedleDrop like a real desktop app.

| Platform | Installer | Bundled Prerequisites |
| :--- | :--- | :--- |
| **Windows (x64 Installer)** | [NeedleDrop-Setup-Windows-x64.exe](https://github.com/MrRykon/needledrop/releases/latest/download/NeedleDrop-Setup-Windows-x64.exe) | Python runtime, `spotDL`, `yt-dlp`, `Mutagen`, `FFmpeg`, Picard tag support, Desktop shortcut |
| **Windows (x64 Portable ZIP)** | [NeedleDrop-Portable-Windows-x64.zip](https://github.com/MrRykon/needledrop/releases/latest/download/NeedleDrop-Portable-Windows-x64.zip) | No installer needed — unzip anywhere & run `NeedleDrop.exe` (fewer SmartScreen prompts) |
| **macOS** | [NeedleDrop-macOS.dmg](https://github.com/MrRykon/needledrop/releases/latest/download/NeedleDrop-macOS.dmg) | Python runtime, `spotDL`, `yt-dlp`, `Mutagen`, `FFmpeg`, ad-hoc signed `.app` bundle |
| **Linux (x64)** | [NeedleDrop-Linux-x64.tar.gz](https://github.com/MrRykon/needledrop/releases/latest/download/NeedleDrop-Linux-x64.tar.gz) | Python runtime, `spotDL`, `yt-dlp`, `Mutagen`, `FFmpeg`, `.desktop` entry & `install.sh` |
| **SHA-256 Checksums** | [SHA256SUMS.txt](https://github.com/MrRykon/needledrop/releases/latest/download/SHA256SUMS.txt) | Official build checksums + GitHub Build Provenance Attestation |

> [Browse all releases & release notes](https://github.com/MrRykon/needledrop/releases/latest) · Push a version tag (`git tag v0.5.1 && git push origin v0.5.1`) or trigger the **Release Desktop App** GitHub Action to build, smoke-test, attest, and publish all installers automatically in CI.

---

## App Showcase

### Launch Screen & First-Run Setup Wizard

<table>
  <tr>
    <td width="50%" align="center" valign="top">
      <img src="docs/assets/needledrop-splash.png" alt="NeedleDrop Branded Launch Loading Screen" width="100%">
      <br><sub><strong>Branded Launch Loading Screen</strong> — Matte-obsidian canvas with animated spinning vinyl grooves, vermilion stylus, and live prerequisite verification.</sub>
    </td>
    <td width="50%" align="center" valign="top">
      <img src="docs/assets/needledrop-setup.png" alt="NeedleDrop First-Run Setup Wizard" width="100%">
      <br><sub><strong>First-Run Setup Wizard</strong> — Verifies bundled <code>spotDL</code>, <code>yt-dlp</code>, <code>FFmpeg</code>, and <code>Mutagen</code> automatically before choosing format, library folder, folder organization, and theme.</sub>
    </td>
  </tr>
</table>

### Main Studio Workspace & MusicBrainz Tag Editor
*Single & batch drop bar, metadata inspector with inline **Save in album/playlist folder** bar, live lossless size estimation, preserved-tag checklist, and inline tag editor featuring one-click **Enrich via MusicBrainz** and batch metadata apply.*

<div align="center">
  <img src="docs/assets/needledrop-ui.png" alt="NeedleDrop Main Studio Workspace and Inline MusicBrainz Tag Editor" width="100%">
</div>

### Manage Folders & Smart Playlists
*Pick your active music library folder, browse albums and singles, scan for duplicates, move or duplicate songs across folders, auto-organize loose tracks, and create playlist folders driven by genre, artist, album, year, format, or manual song picks.*

<table>
  <tr>
    <td width="50%" align="center" valign="top">
      <img src="docs/assets/needledrop-folders.png" alt="NeedleDrop Manage Folders View with Smart Playlist Rules and Bulk Move or Duplicate Bar" width="100%">
      <br><sub><strong>Manage Folders</strong> — Active library selector, sidebar folder tree with smart <code>Auto-Copy</code> / <code>Auto-Move</code> rule badges, duplicate scanner, genre/artist filters, and bulk <strong>Move Here</strong> / <strong>Duplicate (Copy) Here</strong> bar.</sub>
    </td>
    <td width="50%" align="center" valign="top">
      <img src="docs/assets/needledrop-create-folder.png" alt="NeedleDrop Create Music Folder Dialog with Duplicate vs Move Mode and Rule Chips" width="100%">
      <br><sub><strong>Create Music Folder</strong> — Choose <strong>Duplicate / Copy (Playlist Mode)</strong> or <strong>Move (Organize Mode)</strong>, filter by genre/artist/album chips or pick specific songs across albums, and auto-apply rules to future downloads.</sub>
    </td>
  </tr>
</table>

### Dark Studio Theme & Synced Lyrics Preview
*Adaptive matte-obsidian dark theme with synchronized `.lrc` lyrics preview, optional sidecar `.lrc` export, track filtering, and album batch selection.*

<div align="center">
  <img src="docs/assets/needledrop-dark.png" alt="NeedleDrop Dark Studio Theme with Synced Lyrics Preview and Tracklist" width="100%">
</div>

### Studio Settings & Library, History + Audio Mini-Player

<table>
  <tr>
    <td width="50%" align="center" valign="top">
      <img src="docs/assets/needledrop-settings.png" alt="NeedleDrop Studio Settings Modal with MusicBrainz Picard and EBU R128" width="100%">
      <br><sub><strong>Studio Settings (Dark Theme)</strong> — Theme override, default format &amp; bitrate, parallel download concurrency, folder organization, live filename template preview, temporary cache cleaner, EBU R128 normalization, and opt-in MusicBrainz Picard auto-enrichment.</sub>
    </td>
    <td width="50%" align="center" valign="top">
      <img src="docs/assets/needledrop-library.png" alt="NeedleDrop Library and History View with Docked Audio Mini-Player" width="100%">
      <br><sub><strong>Library &amp; History + Mini-Player</strong> — Stats dashboard, search &amp; format filters, quick access to <strong>Manage Folders</strong>, embedded tag inspector, <code>.m3u</code> export, and active docked audio preview player.</sub>
    </td>
  </tr>
</table>

---

## Features

- **Real Desktop App Window** — Built on `pywebview` with native OS folder picker, file manager reveal, **Open Folder** on finished downloads, custom vinyl-and-vermilion icon, and zero console window.
- **Smart In-Place Updates & Complete Uninstallation** — Installing a newer version into the same folder automatically detects the existing version, explains that it will update in place (preserving settings, history, rules, and music), removes stale runtime files, and switches the wizard to **Update**. Uninstalling removes all NeedleDrop binaries, shortcuts, registry entries, settings, credentials, caches, logs, temp folders, and optional `stems_venv` — without ever deleting your downloaded music files.
- **Music Player & 2000s Light-Show Visualizer** — Dedicated **Music Player** tab (`4`) that reads your installed music library and drives 4 classic audio-reactive color/light presets (**Alchemy**, **Battery**, **Bars & Peaks**, and **Ambience**) with **Auto-Cycle**, **Fullscreen** (`F`), preset cycling (`V`), **Live Synced Lyrics** overlay, and instant **Demo Light Show**.
- **5-Band Real-Time Graphic Equalizer & Sleep Timer** — Native Web Audio `BiquadFilterNode` EQ (`60 Hz`, `230 Hz`, `910 Hz`, `3.6 kHz`, `14 kHz`) with 6 persisted presets (**Flat**, **Bass Boost**, **Vocal**, **Electronic**, **Acoustic**, **Late Night**), plus a **Sleep Timer** (`Off`, `15m`, `30m`, `60m`) with smooth 5-second linear fade-out.
- **Stem Studio (Karaoke, Acapella & Multi-Stem Export)** — Dedicated **Stem Studio** tab (`5`) inspired by [`danielravina/stemkit`](https://github.com/danielravina/stemkit) (MIT). Split any installed library track or YouTube/Spotify URL into **4 or 6 stems** (`Vocals`, `Drums`, `Bass`, `Guitar`, `Piano`, `Other`) with sample-synchronized DAW playback (Mute, Solo, per-stem faders, **All / Karaoke / Acapella / Drums + Bass** presets) and **WAV / FLAC / MP3** mix export.
  - **Instant Fast DSP (Zero Extra Download):** Uses bundled FFmpeg spectral/mid-side separation immediately for quick Karaoke & practice.
  - **Optional AI Studio Demucs (~2 GB one-time download):** Click **Install AI Engine (~2 GB)** inside Stem Studio to install PyTorch & Demucs (`htdemucs` / `htdemucs_6s`) into a private managed environment with automatic CUDA / MPS / CPU detection.
- **Performance Maintenance & Optimizations** — Bounded thread-safe library tag scan cache (`_TAG_SCAN_CACHE`, keyed by path, `mtime_ns`, and file size), cached durations in `.m3u8` export, offscreen canvas loop pausing (`content-visibility: auto` + `IntersectionObserver` fallback + tab visibility guard), debounced library search, and `DocumentFragment` batch list rendering.
- **Pause, Resume, Pause All, ETA & Retry Failed Queue** — Pause and resume active single or album downloads mid-flight (both live jobs and Demo Mode), view live ETA on multi-track batches, pause/resume everything with one click, and retry only failed tracks from partial album batches.
- **Optimized High-Quality Downloads** — Configurable parallel album workers (1–6 tracks, default `3`), bounded in-memory cover-art caching, concurrent cover/lyrics prefetching, `yt-dlp` multi-fragment downloads, quality-prioritized audio selectors (`320 kbps` MP3, `192 kbps` OPUS, `256 kbps` M4A/AAC, fast lossless FLAC level 5), and automatic `yt-dlp` fallback.
- **Automatic Album & Playlist Folders** — Defaults to `Artist / Album` organization (grouping collaborations under `album_artist`), plus an editable inline **Save in album/playlist folder** bar directly inside the Inspector.
- **Zero-Setup Bundled Prerequisites** — Ships with `imageio-ffmpeg` (plus automatic system FFmpeg detection), `spotDL`, `yt-dlp`, `Mutagen`, `syncedlyrics`, `pykakasi`, `ytmusicapi`, `certifi`, and `SpotipyFree`.
- **Multi-Provider Adapter Architecture & Playlist Conversion** — Decoupled adapters for Spotify, Apple Music, Amazon Music (including `.amz` descriptors), YouTube, YT Music, SoundCloud, Bandcamp, Qobuz, Tidal, and Deezer, plus cross-platform `.m3u` / `.json` / `.txt` playlist conversion via ISRC and `rapidfuzz` matching.
- **MusicBrainz Picard-Compatible Metadata & In-Place Tag Editor** — Edit embedded tags (`Title`, `Artists`, `Album`, `Album Artist`, `Year`, `Track #`, `Genre`, `Label`, `ISRC`, and cover art) directly on any library file with MusicBrainz WS/2 enrichment across FLAC, MP3, WAV, M4A, ALAC, AAC, and OPUS.
- **Manage Folders, Format Converter, Smart Playlists & Duplicate Scanner** — Choose your active music folder, rename folders, delete empty folders, export `.m3u8` playlists, bulk-convert selected tracks between FLAC / MP3 / OPUS / M4A / ALAC / WAV via bundled FFmpeg (preserving tags, art, and lyrics + optional EBU R128), move or duplicate songs across custom folders with auto-rules, jump directly to **Split Stems**, and scan/clean duplicate audio files.
- **Maintenance & Temporary Cache Cleaner** — Inspect and clear temporary download bundles and scratch transcode files directly from **Settings → Temporary Cache** without touching your music library, settings, or Deno engine.
- **Upgraded Studio Mini-Player, Library & History** — Play any folder as a queue with embedded cover art, **Shuffle**, **Repeat** (`Off` / `All` / `One`), **Playback Speed** (`0.75×`–`1.5×`), synced lyrics strip, keyboard shortcuts (`1`–`5`/`N`/`P`/`S`/`R`/`M`/`L`/`F`/`V`/`Space`), stats, filters, sorting, and one-click Mutagen header inspection.
- **Adaptive Light & Dark Studio Themes + Keyboard Shortcuts** — Honors OS color preference automatically with a 3-state override (`System` / `Light` / `Dark`), `?` shortcuts overlay, and `Ctrl/Cmd + ,` Settings shortcut.
- **Hardened Privacy-First Security** — Loopback-only CORS, SSRF-guarded cover art fetches with a 10 MB cap, `no-referrer` policy, `0600` credential storage, secret-redacted JSON logs, safe subprocess execution without `shell=True`, zero telemetry, and no DRM bypass logic.

---

## How It Works

```mermaid
flowchart TD
    A["URLs, .amz Files, .m3u/.txt Playlists, or Search"] --> B["NeedleDrop Studio UI / CLI"]
    B --> C{"Provider Registry"}
    C -->|"spotify"| D1["Spotify Adapter (spotDL)"]
    C -->|"apple_music"| D2["Apple Music Adapter (iTunes Lookup / external CLI)"]
    C -->|"amazon_music"| D3["Amazon Music Adapter (.amz XML / external CLI)"]
    C -->|"multi_provider"| D4["Multi-Provider Adapter (yt-dlp / external CLI)"]
    D1 --> E["Pipeline Runner (Concurrency, Backoff, SQLite Dedup)"]
    D2 --> E
    D3 --> E
    D4 --> E
    E --> F["Opt-in MusicBrainz WS/2 + Cover Art Archive"]
    F --> G["Bundled FFmpeg (Transcode + Optional EBU R128)"]
    G --> H["Picard-Compatible Mutagen Tagger"]
    H --> I["FLAC / ALAC / WAV / OPUS / M4A / MP3 + .lrc + Library"]
```

---

## Supported Formats

| Format | Container / Codec | Quality Profile | Best For |
| :--- | :--- | :--- | :--- |
| **`FLAC`** *(default)* | Free Lossless Audio Codec | Lossless, bit-accurate container | Archiving, hi-fi players, Plex/Jellyfin |
| **`ALAC`** | Apple Lossless in `.m4a` | Lossless, native Apple container | Apple Music / Finder / iOS |
| **`WAV`** | Uncompressed PCM | Lossless, zero compression | Audio editing, DAWs, CD burning |
| **`OPUS`** | Ogg Opus | Transparent VBR | Modern streaming, compact libraries |
| **`AAC` / `M4A`** | MP4 / AAC | High-efficiency AAC | Apple devices & modern mobile players |
| **`MP3`** | MPEG-1 Layer III | Up to 320 kbps CBR/VBR | Universal car & hardware compatibility |

---

## Multi-Provider Support & Auth Matrix

NeedleDrop uses decoupled adapters (`needledrop/providers/`) behind a common `ProviderAdapter` interface. **NeedleDrop does not bundle DRM bypass logic**—when a platform requires a subscription, session cookies, or prior purchases, explicit `external_cli` mode delegates to tools you install yourself.

| Adapter | Platforms | Public Links (`metadata_fallback`) | Direct / Authenticated (`authenticated_direct` / `external_cli`) | Requirements & Reference Projects |
| :--- | :--- | :---: | :---: | :--- |
| **`spotify`** | Spotify tracks, albums, playlists, artists | Yes (`spotDL` + match) | Optional API creds (`NEEDLEDROP_SPOTIFY_CLIENT_ID` / `CLIENT_SECRET`) | Public links work with **no login**. Built on `spotDL`. |
| **`apple_music`** | Apple Music songs, albums, playlists | Songs & albums (iTunes Lookup API + match) | Playlists / ALAC / AAC via `external_cli` | Direct mode requires **Apple Music subscription + cookies** (`NEEDLEDROP_APPLE_MUSIC_COOKIES_PATH`) and local [`gamdl`](https://github.com/glomatico/gamdl) or [`apple-music-downloader`](https://github.com/zhaarey/apple-music-downloader). |
| **`amazon_music`** | Amazon Music URLs & `.amz` descriptors | Parses `.amz` XML / ASIN + match | `.amz` via `clamz`; URLs via `lucidadl` / `lucida-flow` | `.amz` direct download requires **prior Amazon MP3 purchases** + local [`clamz`](https://github.com/wlevine/clamz). Catalog URLs delegate to [`lucidadl`](https://github.com/Jude-A/lucidadl) or [`lucida-flow`](https://github.com/ryanlong1004/lucida-flow). |
| **`multi_provider`** | YouTube, YT Music, SoundCloud, Bandcamp, Qobuz, Tidal, Deezer | YouTube, SoundCloud, Bandcamp, search (`yt-dlp`) | Qobuz / Tidal / Deezer via `external_cli` | Qobuz, Tidal, and Deezer direct lossless require **active subscription + token** (`NEEDLEDROP_<SERVICE>_TOKEN`) and local [`streamrip`](https://github.com/nathom/streamrip) (`rip`) or [`mdl`](https://github.com/labithiotis/mdl). |

> See [docs/migration-plan.md](docs/migration-plan.md) for the full 6-PR phased migration roadmap and architecture diagram.

---

## Metadata Preservation Matrix (Picard-Compatible)

NeedleDrop writes MusicBrainz Picard-compatible tags via `Mutagen` across all supported containers (clean MIT implementation following the public [Picard Tag Mapping](https://picard-docs.musicbrainz.org/en/latest/appendices/tag_mapping.html) specification — **no GPL-2.0 source code is copied from `metabrainz/picard`**).

| Metadata Field | FLAC (Vorbis) | MP3 (ID3v2.4) | M4A / ALAC / AAC (MP4) | OPUS (Vorbis) | WAV (ID3v2.4) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Title** | `title` | `TIT2` | `©nam` | `title` | `TIT2` |
| **Artist(s)** | `artist` | `TPE1` | `©ART` | `artist` | `TPE1` |
| **Album Artist** | `albumartist` | `TPE2` | `aART` | `albumartist` | `TPE2` |
| **Album** | `album` | `TALB` | `©alb` | `album` | `TALB` |
| **Year / Date** | `date` | `TDRC` | `©day` | `date` | `TDRC` |
| **Track / Total** | `tracknumber` / `tracktotal` | `TRCK` (`n/total`) | `trkn` | `tracknumber` / `tracktotal` | `TRCK` (`n/total`) |
| **Disc / Total** | `discnumber` / `disctotal` | `TPOS` (`n/total`) | `disk` | `discnumber` / `disctotal` | `TPOS` (`n/total`) |
| **Genre** | `genre` | `TCON` | `©gen` | `genre` | `TCON` |
| **Label** | `label` | `TPUB` | `----:com.apple.iTunes:LABEL` | `label` | `TPUB` |
| **ISRC** | `isrc` | `TSRC` | `----:com.apple.iTunes:ISRC` | `isrc` | `TSRC` |
| **MusicBrainz Recording ID** | `musicbrainz_trackid` | `UFID:http://musicbrainz.org` | `----:com.apple.iTunes:MusicBrainz Track Id` | `musicbrainz_trackid` | `UFID:http://musicbrainz.org` |
| **MusicBrainz Album / Artist / RG ID** | `musicbrainz_*id` | `TXXX:MusicBrainz * Id` | `----:com.apple.iTunes:MusicBrainz * Id` | `musicbrainz_*id` | `TXXX:MusicBrainz * Id` |
| **Album Cover Art** | `PICTURE` block | `APIC` (Type 3) | `covr` | `metadata_block_picture` | `APIC` (Type 3) |
| **Lyrics** | `lyrics` | `USLT` | `©lyr` | `lyrics` | `USLT` |

> **Opt-in enrichment:** MusicBrainz WS/2 lookups (ISRC first, fuzzy `rapidfuzz` fallback, rate-limited to 1 req/s, plus [Cover Art Archive](https://coverartarchive.org/) `front-500` cover URLs) are **disabled by default** (`enrich_musicbrainz: false`) so NeedleDrop sends no unsolicited external metadata requests unless you enable it in Settings, the Tag Editor, or via `--picard` / `--enrich`. If you have the desktop MusicBrainz Picard app installed, you can also open downloaded tracks directly in it with `needledrop tag --open-in-picard`.

---

## Security & Privacy

- **Loopback-only CORS** — The local API allows origins matching `http(s)://localhost(:port)` and `http(s)://127.0.0.1(:port)` only (no wildcard `*`).
- **SSRF & size guards** — Remote cover art fetches validate public `http`/`https` URLs (`is_safe_public_http_url` blocks `localhost`, `*.local`, loopback, private, link-local, multicast, reserved, and unspecified IPs) and enforce a **10 MB streaming cap**.
- **Referrer & telemetry policy** — `web/index.html` sets `<meta name="referrer" content="no-referrer">`. NeedleDrop includes **zero analytics, telemetry, or tracking**.
- **Safe subprocess execution** — External CLI adapters and `open_in_picard` run without `shell=True`, reject arguments starting with `-` (argument-injection guard), and apply explicit timeouts.
- **Protected credentials & logs** — Secrets are stored in `credentials.json` with `0600` POSIX permissions (env vars take precedence) and structured JSON logs redact sensitive keys.
- **Opt-in metadata & no DRM bypass** — MusicBrainz lookups are opt-in, and NeedleDrop contains no malware, obfuscated loaders, or DRM decryption/bypass code.
- **License hygiene** — Clean MIT-licensed implementation; no GPL-2.0 source code is copied from `metabrainz/picard`.

### Verifying Downloads & OS Security Warnings

NeedleDrop's binaries are built directly from public source on GitHub Actions, include **Windows PE `VERSIONINFO` metadata**, strip unused `setuptools` CLI executables, disable UPX packing, ad-hoc sign macOS `.app` bundles, publish **`SHA256SUMS.txt`**, and attach **GitHub Build Provenance Attestations**.

- **Verify checksums before running:**
  - **Windows (PowerShell):** `Get-FileHash NeedleDrop-Setup-Windows-x64.exe -Algorithm SHA256` (compare with `SHA256SUMS.txt`)
  - **macOS / Linux:** `shasum -a 256 -c SHA256SUMS.txt --ignore-missing` or `sha256sum -c SHA256SUMS.txt --ignore-missing`
  - **GitHub Attestation:** `gh attestation verify NeedleDrop-Setup-Windows-x64.exe -R MrRykon/needledrop`
- **Windows SmartScreen ("Windows protected your PC"):** Independent open-source apps without a paid Authenticode code-signing certificate lack SmartScreen reputation at first. If SmartScreen appears on the `.exe` installer, click **More info → Run anyway** (after verifying the hash), or download **`NeedleDrop-Portable-Windows-x64.zip`**, unzip it, and run `NeedleDrop.exe` directly. *(For signed builds, add `WINDOWS_CERT_PFX_BASE64` and `WINDOWS_CERT_PASSWORD` repository secrets — the release workflow signs both binaries automatically.)*
- **macOS Gatekeeper:** Bundles are ad-hoc signed so Apple Silicon won't report the app as "damaged." On first launch, right-click `NeedleDrop.app` → **Open** (or run `xattr -cr /Applications/NeedleDrop.app` after verifying `SHA256SUMS.txt`). To uninstall completely (keeping your music), run `Uninstall NeedleDrop.command` inside the DMG. *(Optional signing: set `MACOS_SIGN_IDENTITY` secret.)*
- **Linux:** Extract `NeedleDrop-Linux-x64.tar.gz` and run `./NeedleDrop/install.sh` (zero `sudo`) — it installs to `~/.local/share/NeedleDrop`, detects and upgrades existing versions in place, and registers the desktop launcher and icon. To uninstall completely (keeping your music), run `~/.local/share/NeedleDrop/uninstall.sh`.

---

## Configuration, Secrets & CLI

NeedleDrop stores configuration, credentials, cache, and history in standard OS locations via `platformdirs`:

| Data | Linux / CachyOS / Arch (XDG) | macOS | Windows |
| :--- | :--- | :--- | :--- |
| **Config & Secrets** | `$XDG_CONFIG_HOME/needledrop/` (`~/.config/needledrop/`) | `~/Library/Application Support/needledrop/` | `%APPDATA%\needledrop\` |
| **Dedup Cache (SQLite)** | `$XDG_CACHE_HOME/needledrop/dedup.sqlite3` | `~/Library/Caches/needledrop/dedup.sqlite3` | `%LOCALAPPDATA%\needledrop\Cache\dedup.sqlite3` |
| **History & Logs** | `$XDG_DATA_HOME/needledrop/` (`~/.local/share/needledrop/`) | `~/Library/Application Support/needledrop/` | `%LOCALAPPDATA%\needledrop\` |

Secrets live in `credentials.json` (`0600` on POSIX) and are overridden by `NEEDLEDROP_<PROVIDER>_<KEY>` environment variables. Legacy files under `~/.needledrop/` migrate automatically on first run. Override directories with `NEEDLEDROP_CONFIG_DIR`, `NEEDLEDROP_CACHE_DIR`, or `NEEDLEDROP_DATA_DIR`.

### CLI Subcommands

```bash
# Default: launch the web UI (backwards compatible)
python -m needledrop --port 8000 --open

# List registered provider adapters, modes & auth requirements
python -m needledrop providers --json

# Show resolved XDG config, cache, data & log paths
python -m needledrop config paths

# Inspect a Spotify / Apple Music / Amazon / .amz / YouTube target
python -m needledrop inspect "https://music.apple.com/us/album/example/123456" --json

# Dry-run download with structured JSON logs, concurrency, and optional MusicBrainz enrichment
python -m needledrop --log-format json download "https://open.spotify.com/track/..." --format flac --picard --dry-run

# Inspect, enrich via MusicBrainz, or open local audio files in MusicBrainz Picard
python -m needledrop tag song.flac --enrich --dry-run --json
python -m needledrop tag song.flac --open-in-picard

# Convert a playlist (.m3u/.json/.txt) against a target catalog JSON (ISRC + fuzzy matching)
python -m needledrop convert-playlist source.m3u --target-catalog catalog.json --output matched.m3u
```

**Exit codes:** `0` OK · `1` General error · `2` Usage error · `3` Auth/session required · `4` Network/rate-limit error · `5` Missing external CLI dependency · `6` Partial batch failure.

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

### Run Tests (100% Offline in CI)

```bash
uv run pytest -v -m "not live" --record-mode=none --block-network --allowed-hosts=127.0.0.1 tests/test_needledrop.py tests/test_providers_architecture.py tests/test_picard_and_security.py tests/test_library_folders.py tests/test_stems.py tests/test_packaging_installer.py tests/utils/test_deno.py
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
├── needledrop/                 # Backend, library, stems, providers, metadata, pipeline, config, desktop & API
│   ├── __main__.py             # Unified CLI (serve, inspect, download, tag, convert-playlist, providers, config)
│   ├── desktop.py              # Native pywebview app, Windows AppUserModelID & mutex, BMP icon, log & --smoke-test
│   ├── downloader.py           # Pause/resume, parallel high-quality downloader, cover cache, tagger & cache cleaner
│   ├── library.py              # Manage Folders scanner (bounded tag cache), move/duplicate playlists, rules & dup scan
│   ├── stems.py                # Stem Studio engine (bundled FFmpeg Fast DSP + optional ~2 GB Demucs AI) & mix export
│   ├── models.py               # Pydantic v2 schemas (JobStage, FolderRule, StemProject, StemJobStatus, ...)
│   ├── server.py               # FastAPI REST/SSE API (loopback CORS, /api/jobs, /api/folders, /api/stems, ...)
│   ├── config/                 # XDG paths, ConfigStore, SecretsStore (0600) & JSON logging
│   ├── metadata/               # MusicBrainz WS/2 enricher & Picard launcher (clean MIT code)
│   ├── providers/              # Decoupled adapters (spotify, apple_music, amazon_music, multi_provider)
│   └── pipeline/               # Concurrent runner, backoff, SQLite dedup, FFmpeg converter & playlist matcher
├── docs/
│   ├── assets/                 # Hero banner, icon, splash, setup, light/dark UI, Manage Folders, settings & library
│   └── migration-plan.md       # Phased PR roadmap & architecture diagram
├── web/                        # Studio UI (Music Player, 2000s visualizers, EQ, Stem Studio, Folders & mini-player)
│   ├── visualizer.js           # Web Audio 5-band EQ + Alchemy, Battery, Bars & Peaks, and Ambience visualizers
│   └── stems.js                # Sample-synchronized multi-stem DAW mixer (Mute, Solo, Karaoke/Acapella presets)
├── packaging/
│   ├── generate_brand_assets.py # 4x AA icon, BMP ICO & installer bitmap generator
│   ├── icons/                  # needledrop.png & 7-size BMP-encoded needledrop.ico
│   ├── windows/                # Inno Setup 6 (upgrade detection & clean uninstall), version_info.txt & bitmaps
│   ├── macos/build_dmg.sh      # macOS codesigned .dmg packager + Uninstall NeedleDrop.command
│   ├── linux/build_appimage.sh # Linux bundle, smart upgrade install.sh, clean uninstall.sh & AppImage packager
│   └── needledrop.spec         # Hardened PyInstaller spec (AV-cleaned, upx=False, all runtime data bundled)
├── .github/workflows/
│   ├── release-app.yml         # CI matrix building, smoke-testing, Windows install/upgrade/uninstall test & release
│   ├── standard-checks.yml     # Code style & typing checks
│   └── tests.yml               # Cross-platform pytest suite
├── spotdl/                     # Upstream spotDL engine (MIT)
└── tests/
    ├── test_needledrop.py
    ├── test_providers_architecture.py
    ├── test_picard_and_security.py
    ├── test_library_folders.py
    ├── test_stems.py
    └── test_packaging_installer.py
```

---

## Credits & Upstream

NeedleDrop is built directly on **[spotDL/spotify-downloader](https://github.com/spotdl/spotify-downloader)** (MIT License), alongside [yt-dlp](https://github.com/yt-dlp/yt-dlp), [Mutagen](https://github.com/quodlibet/mutagen), [imageio-ffmpeg](https://github.com/imageio/imageio-ffmpeg), [FFmpeg](https://ffmpeg.org/), [FastAPI](https://fastapi.tiangolo.com/), [platformdirs](https://github.com/tox-dev/platformdirs), [rapidfuzz](https://github.com/rapidfuzz/RapidFuzz), and [pywebview](https://pywebview.flowrl.com/).

Stem Studio separation workflow and Karaoke / Acapella DAW mixer design inspired by **[danielravina/stemkit](https://github.com/danielravina/stemkit)** (MIT License).

Metadata enrichment and cross-container tag mapping follow the public [MusicBrainz Picard](https://picard.musicbrainz.org) (`metabrainz/picard`, tag mapping specification only) and [Cover Art Archive](https://coverartarchive.org/) specifications.

Multi-provider architecture informed by [gamdl](https://github.com/glomatico/gamdl), [apple-music-downloader](https://github.com/zhaarey/apple-music-downloader), [lucidadl](https://github.com/Jude-A/lucidadl), [lucida-flow](https://github.com/ryanlong1004/lucida-flow), [clamz](https://github.com/wlevine/clamz), [mdl](https://github.com/labithiotis/mdl), and [streamrip](https://github.com/nathom/streamrip).

Licensed under the **MIT License** — see [LICENSE](LICENSE).
