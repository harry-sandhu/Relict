"""Minimal localhost-only static file server for the dashboard build.
Binds to 127.0.0.1 only; serves pre-built static files and the exported
data.json. No write endpoints, no external network exposure."""
from __future__ import annotations

import functools
import http.server
import webbrowser
from pathlib import Path


def serve_dashboard(dist_dir: Path, port: int = 8743, open_browser: bool = True) -> None:
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(dist_dir))
    with http.server.ThreadingHTTPServer(("127.0.0.1", port), handler) as httpd:
        url = f"http://127.0.0.1:{port}/"
        print(f"Global dashboard serving at {url} (Ctrl+C to stop)")
        if open_browser:
            try:
                webbrowser.open(url)
            except Exception:
                pass
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\nStopped.")
