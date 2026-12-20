# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec bundling NeedleDrop desktop app + all prerequisites (spotDL, yt-dlp, Mutagen, FFmpeg)."""

import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_submodules

ROOT = Path(SPECPATH).resolve().parent

datas = [
    (str(ROOT / "web"), "web"),
    (str(ROOT / "packaging" / "icons"), "packaging/icons"),
]
binaries = []
hiddenimports = [
    "uvicorn.logging",
    "uvicorn.loops.auto",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.lifespan.on",
    "needledrop.server",
    "needledrop.downloader",
    "needledrop.library",
    "needledrop.models",
    "needledrop.desktop",
    "clr",
    "webview.platforms.winforms",
    "webview.platforms.edgechromium",
    "_cffi_backend",
]

# Bundle imageio-ffmpeg static FFmpeg executable so users need zero manual setup
datas += collect_data_files("imageio_ffmpeg")

# Core runtime packages (fail the build loudly if any required package fails to collect)
for pkg in (
    "spotdl",
    "yt_dlp",
    "ytmusicapi",
    "pykakasi",
    "text_unidecode",
    "certifi",
    "SpotipyFree",
    "spotapi",
    "curl_cffi",
    "mutagen",
    "syncedlyrics",
    "webview",
):
    p_datas, p_bins, p_hidden = collect_all(pkg)
    datas += p_datas
    binaries += p_bins
    hiddenimports += p_hidden

# Optional / platform-specific packages
for pkg in ("yt_dlp_ejs", "dateutil", "validators", "pythonnet", "clr_loader"):
    try:
        p_datas, p_bins, p_hidden = collect_all(pkg)
        datas += p_datas
        binaries += p_bins
        hiddenimports += p_hidden
    except Exception:
        pass

hiddenimports += collect_submodules("spotdl")
hiddenimports += collect_submodules("needledrop")

icon_file = str(
    ROOT / "packaging" / "icons" / ("needledrop.ico" if sys.platform == "win32" else "needledrop.png")
)

a = Analysis(
    [str(ROOT / "needledrop" / "desktop.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "numpy", "scipy", "pandas"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="NeedleDrop",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=icon_file,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="NeedleDrop",
)

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="NeedleDrop.app",
        icon=str(ROOT / "packaging" / "icons" / "needledrop.png"),
        bundle_identifier="com.mrrykon.needledrop",
        info_plist={
            "CFBundleDisplayName": "NeedleDrop",
            "CFBundleName": "NeedleDrop",
            "CFBundleShortVersionString": "0.2.1",
            "NSHighResolutionCapable": True,
        },
    )
