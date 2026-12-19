"""Command-line entrypoint to launch the NeedleDrop web UI."""

from __future__ import annotations

import argparse
import threading
import webbrowser

import uvicorn


def main() -> None:
    """Parse CLI arguments and launch the NeedleDrop FastAPI server."""
    parser = argparse.ArgumentParser(
        prog="needledrop",
        description="Launch the NeedleDrop lossless Spotify & YouTube music downloader UI.",
    )
    parser.add_argument("--host", default="127.0.0.1", help="Host address to bind (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8000, help="Port to listen on (default: 8000)")
    parser.add_argument("--open", action="store_true", help="Open NeedleDrop in the default web browser")
    args = parser.parse_args()

    if args.open:
        url = f"http://{args.host}:{args.port}"
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()

    uvicorn.run("needledrop.server:app", host=args.host, port=args.port, reload=False)


if __name__ == "__main__":
    main()
