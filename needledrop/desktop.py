"""Standalone native desktop window launcher for NeedleDrop (pywebview + FastAPI)."""

from __future__ import annotations

import ctypes
import io
import json
import logging
import multiprocessing
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path
from typing import Any, Optional

import uvicorn

from needledrop import __version__
from needledrop.config.paths import get_app_paths

logger = logging.getLogger(__name__)


def _ensure_std_streams() -> None:
    """Provide devnull streams with valid fileno() in console=False frozen GUI builds."""
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115


def _configure_desktop_logging() -> Path:
    """Attach a persistent log file so frozen GUI startup issues are diagnosable."""
    log_dir = get_app_paths().log_dir
    log_file = log_dir / "desktop.log"
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        root_logger = logging.getLogger()
        already_attached = any(
            isinstance(h, logging.FileHandler)
            and Path(getattr(h, "baseFilename", "")) == log_file
            for h in root_logger.handlers
        )
        if not already_attached:
            handler = logging.FileHandler(log_file, encoding="utf-8")
            handler.setFormatter(
                logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
            )
            root_logger.addHandler(handler)
            if root_logger.level == logging.NOTSET or root_logger.level > logging.INFO:
                root_logger.setLevel(logging.INFO)
    except OSError:
        pass
    return log_file


_WIN_APP_MUTEX: Any = None


def _acquire_windows_app_mutex() -> None:
    """Create a named mutex on Windows so the installer/uninstaller can detect running instances."""
    global _WIN_APP_MUTEX
    if sys.platform != "win32":
        return
    try:
        _WIN_APP_MUTEX = ctypes.windll.kernel32.CreateMutexW(  # type: ignore[attr-defined]
            None, False, "NeedleDropStudioAppMutex"
        )
    except Exception as exc:  # noqa: BLE001
        logger.debug("Could not create Windows app mutex: %s", exc)


def _set_windows_app_id() -> None:
    """Set explicit AppUserModelID so the Windows taskbar displays NeedleDrop's icon."""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(  # type: ignore[attr-defined]
            "MrRykon.NeedleDrop.Studio"
        )
    except Exception as exc:  # noqa: BLE001
        logger.debug("Could not set Windows AppUserModelID: %s", exc)


def _bundle_root() -> Path:
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))


def _resolve_icon_path() -> Path:
    icon_dir = _bundle_root() / "packaging" / "icons"
    return icon_dir / ("needledrop.ico" if sys.platform == "win32" else "needledrop.png")


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_for_server(
    port: int,
    error_box: Optional[list[BaseException]] = None,
    timeout_sec: float = 25.0,
) -> bool:
    deadline = time.monotonic() + timeout_sec
    health_url = f"http://127.0.0.1:{port}/api/health"
    while time.monotonic() < deadline:
        if error_box:
            return False
        try:
            with urllib.request.urlopen(health_url, timeout=1.0) as resp:
                if resp.status == 200:
                    return True
        except Exception:  # noqa: BLE001
            pass
        time.sleep(0.1)
    return False


def _open_native_folder(target: Path) -> bool:
    if not target.exists():
        target.mkdir(parents=True, exist_ok=True)
    try:
        if sys.platform == "win32":
            os.startfile(str(target))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(target)])
        else:
            subprocess.Popen(["xdg-open", str(target)])
        return True
    except OSError as exc:
        logger.warning("Could not open folder %s: %s", target, exc)
        return False


class DesktopBridge:
    """JavaScript API exposed to the NeedleDrop UI inside pywebview."""

    def __init__(self) -> None:
        self._window: Any = None

    def attach_window(self, window: Any) -> None:
        self._window = window

    def get_app_info(self) -> dict[str, Any]:
        """Return runtime info identifying the native desktop host."""
        return {
            "desktop": True,
            "version": __version__,
            "platform": sys.platform,
        }

    def choose_download_folder(self) -> Optional[str]:
        """Open a native OS folder picker and return the chosen path."""
        if self._window is None:
            return None
        try:
            import webview

            folder_mode = (
                webview.FileDialog.FOLDER
                if hasattr(webview, "FileDialog")
                else webview.FOLDER_DIALOG
            )
            selection = self._window.create_file_dialog(folder_mode)
            if selection and len(selection) > 0:
                return str(selection[0])
        except Exception as exc:  # noqa: BLE001
            logger.warning("Folder dialog failed: %s", exc)
        return None

    def open_folder(self, path: str) -> bool:
        """Open the specified folder in Explorer, Finder, or the Linux file manager."""
        if not path:
            return False
        return _open_native_folder(Path(path).expanduser())

    def reveal_file(self, path: str) -> bool:
        """Reveal a downloaded audio file in the native OS file manager."""
        target = Path(path).expanduser()
        if not target.exists():
            return self.open_folder(str(target.parent))
        try:
            if sys.platform == "win32":
                subprocess.Popen(["explorer", "/select,", str(target)])
                return True
            if sys.platform == "darwin":
                subprocess.Popen(["open", "-R", str(target)])
                return True
            return _open_native_folder(target.parent)
        except OSError:
            return _open_native_folder(target.parent)


def _start_backend(port: int) -> tuple[threading.Thread, list[BaseException]]:
    _ensure_std_streams()
    os.environ["NEEDLEDROP_DESKTOP_MODE"] = "1"
    error_box: list[BaseException] = []

    def _run() -> None:
        _ensure_std_streams()
        try:
            from needledrop.server import app as fastapi_app

            uvicorn.run(
                fastapi_app,
                host="127.0.0.1",
                port=port,
                log_level="warning",
                access_log=False,
                log_config=None,
            )
        except BaseException as exc:  # noqa: BLE001
            error_box.append(exc)
            logger.exception("NeedleDrop backend thread failed to start")

    thread = threading.Thread(target=_run, daemon=True, name="needledrop-api")
    thread.start()
    return thread, error_box


def _run_smoke_test() -> int:
    """Headless startup check used in CI to verify frozen desktop builds before release."""
    _ensure_std_streams()
    log_file = _configure_desktop_logging()
    icon_path = _resolve_icon_path()
    report: dict[str, Any] = {
        "version": __version__,
        "platform": sys.platform,
        "frozen": bool(getattr(sys, "frozen", False)),
        "icon_path": str(icon_path),
        "icon_exists": icon_path.exists(),
        "log_file": str(log_file),
    }
    try:
        if not icon_path.exists():
            raise RuntimeError(f"Bundled app icon missing: {icon_path}")

        port = _find_free_port()
        _, error_box = _start_backend(port)
        if not _wait_for_server(port, error_box=error_box, timeout_sec=25.0):
            if error_box:
                raise RuntimeError(f"Backend crashed: {error_box[0]}")
            raise RuntimeError("Backend /api/health timed out during smoke test")

        base = f"http://127.0.0.1:{port}"
        with urllib.request.urlopen(f"{base}/api/health", timeout=5.0) as resp:
            assert resp.status == 200
            health = json.loads(resp.read().decode("utf-8"))
        if not health.get("ffmpeg_available") or not health.get("mutagen_available"):
            raise RuntimeError(f"Missing bundled prerequisite in health check: {health}")
        report["health"] = health

        for route in ("/", "/icon.png", "/favicon.ico", "/api/folders"):
            with urllib.request.urlopen(f"{base}{route}", timeout=5.0) as resp:
                if resp.status != 200:
                    raise RuntimeError(f"Route {route} returned HTTP {resp.status}")

        if sys.platform == "win32":
            import clr
            import webview  # noqa: F401

            clr.AddReference("System.Drawing")
            from System.Drawing import Icon  # type: ignore[import-not-found]

            win_icon = Icon(str(icon_path))
            report["windows_icon_size"] = [win_icon.Width, win_icon.Height]
            win_icon.Dispose()

        # Offline verification of bundled Spotify/YouTube runtime data & native extensions
        import certifi
        import yt_dlp
        from curl_cffi.requests import Session as CurlSession
        from spotdl.download.downloader import Downloader  # noqa: F401
        from spotdl.types.album import Album  # noqa: F401
        from spotdl.types.artist import Artist  # noqa: F401
        from spotdl.types.playlist import Playlist  # noqa: F401
        from spotdl.types.song import Song  # noqa: F401
        from spotdl.utils.formatter import slugify
        from ytmusicapi import YTMusic

        from needledrop.downloader import ensure_spotify_client

        if slugify("Mi Flaca, Mi Amor, Mi Bebé") != "mi-flaca-mi-amor-mi-bebe":
            raise RuntimeError("text_unidecode / slugify Latin check failed")
        if not slugify("東京ナイト"):
            raise RuntimeError("pykakasi dictionary check failed")
        YTMusic()
        if not Path(certifi.where()).is_file():
            raise RuntimeError(f"certifi CA bundle missing: {certifi.where()}")
        curl_session: Any = CurlSession()
        curl_session.close()
        ensure_spotify_client()
        with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True}):
            pass
        report["spotify_pipeline_ready"] = True

        report["ok"] = True
        print(json.dumps(report), flush=True)
        return 0
    except Exception as exc:  # noqa: BLE001
        logger.exception("Desktop smoke test failed")
        report["ok"] = False
        report["error"] = str(exc)
        print(json.dumps(report), flush=True)
        return 1


def _run_browser_fallback(url: str) -> None:
    webbrowser.open(url)
    try:
        while True:
            time.sleep(1.0)
    except KeyboardInterrupt:
        return


def main() -> None:
    """Launch NeedleDrop as a native desktop window (with browser fallback)."""
    _ensure_std_streams()
    log_file = _configure_desktop_logging()
    if "--smoke-test" in sys.argv:
        sys.exit(_run_smoke_test())

    _set_windows_app_id()
    _acquire_windows_app_mutex()
    port = _find_free_port()
    url = f"http://127.0.0.1:{port}/"
    _, error_box = _start_backend(port)
    ready = _wait_for_server(port, error_box=error_box, timeout_sec=25.0)
    if not ready:
        err_msg = f"Backend failed to start (see {log_file})"
        if error_box:
            err_msg = f"{err_msg}: {error_box[0]}"
        logger.error(err_msg)
        if sys.platform == "win32":
            try:
                ctypes.windll.user32.MessageBoxW(0, err_msg, "NeedleDrop Startup Error", 0x10)  # type: ignore[attr-defined]
            except Exception:  # noqa: BLE001
                pass
        sys.exit(1)

    icon_path = _resolve_icon_path()
    try:
        import webview
    except ImportError:
        logger.warning("pywebview unavailable; falling back to default browser.")
        _run_browser_fallback(url)
        return

    try:
        bridge = DesktopBridge()
        webview_cache = get_app_paths().cache_dir / "webview"
        webview_cache.mkdir(parents=True, exist_ok=True)

        window = webview.create_window(
            title="NeedleDrop — Lossless Audio Studio",
            url=url,
            js_api=bridge,
            width=1220,
            height=840,
            min_size=(860, 620),
            background_color="#121211",
        )
        bridge.attach_window(window)

        start_kwargs: dict[str, Any] = {
            "private_mode": False,
            "storage_path": str(webview_cache),
        }
        if icon_path.exists():
            start_kwargs["icon"] = str(icon_path)
        webview.start(**start_kwargs)
    except Exception:  # noqa: BLE001
        logger.exception("Native WebView failed; opening NeedleDrop in default browser.")
        _run_browser_fallback(url)


if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
