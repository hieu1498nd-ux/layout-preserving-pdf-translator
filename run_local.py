"""Cross-platform local launcher for Windows and macOS (no Docker required)."""

from __future__ import annotations

import argparse
import os
import socket
import sys
import threading
import time
import webbrowser
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def _find_available_port(host: str, preferred_port: int, max_attempts: int = 20) -> int:
    for candidate in range(preferred_port, preferred_port + max_attempts):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind((host, candidate))
                return candidate
            except OSError:
                continue
    return preferred_port


def _open_browser_later(url: str) -> None:
    time.sleep(1.3)
    webbrowser.open(url)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Layout-Preserving PDF Translator locally.")
    parser.add_argument("--host", default=os.getenv("HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.getenv("PORT", "8000")))
    parser.add_argument("--no-browser", action="store_true", help="Do not open browser automatically.")
    args = parser.parse_args()

    chosen_port = _find_available_port(args.host, args.port)
    if chosen_port != args.port:
        print(f"Port {args.port} is in use; switching to available port {chosen_port}.")

    from app.config import APP_DATA_DIR

    url = f"http://{args.host}:{chosen_port}"
    print(f"Starting Layout-Preserving PDF Translator at {url}")
    print(f"Data directory: {APP_DATA_DIR}")

    if not args.no_browser:
        threading.Thread(target=_open_browser_later, args=(url,), daemon=True).start()

    import uvicorn

    uvicorn.run("app.main:app", host=args.host, port=chosen_port, reload=False)


if __name__ == "__main__":
    main()
