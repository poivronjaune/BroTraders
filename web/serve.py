"""Serve the web client on this computer (M0-T6)::

    python web\\serve.py
    python web\\serve.py --port 8081

The web client is plain files, so any static web server would do. This one needs
nothing but Python, listens on 127.0.0.1 only (plan M0, decision D4), and avoids
three traps of ``python -m http.server``:

* On Windows, Python reads file types from the registry, which can serve ``.js``
  as text and stop the page from running. The types are fixed here.
* Old copies of the page stay in the browser cache after an update. Nothing is
  cached here.
* It lists folders and serves every file. Here only the web client's own file
  types are served, so this script and the README are not.

The port must match one of ``api.web_origins`` in config/settings.yaml, because the
backend refuses changes from any other web page (docs/user/start.md).
"""

import argparse
import http.server
import sys
from functools import partial
from pathlib import Path

WEB_ROOT = Path(__file__).resolve().parent
HOST = "127.0.0.1"  # deliberately not configurable
DEFAULT_PORT = 8080

TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
}

# The page may talk to the backend on this computer and to nothing else.
SECURITY_HEADERS = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": (
        "default-src 'self'; "
        "connect-src 'self' http://127.0.0.1:* http://localhost:* "
        "ws://127.0.0.1:* ws://localhost:*; "
        "img-src 'self' data:; "
        "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    ),
}


class Handler(http.server.SimpleHTTPRequestHandler):
    extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map, **TYPES}

    def guess_type(self, path):
        return TYPES.get(Path(path).suffix.lower(), "application/octet-stream")

    def _allowed(self) -> bool:
        target = Path(self.translate_path(self.path))
        if target.is_dir():
            target = target / "index.html"
        return target.suffix.lower() in TYPES

    def send_head(self):
        if not self._allowed():
            self.send_error(404, "File not found")
            return None
        return super().send_head()

    def list_directory(self, path):
        self.send_error(404, "File not found")
        return None

    def end_headers(self):
        for name, value in SECURITY_HEADERS.items():
            self.send_header(name, value)
        super().end_headers()

    def log_message(self, format, *args):
        # Only problems: a line per file on every page load is noise.
        status = str(args[1]) if len(args) > 1 else ""
        if status[:1] in ("4", "5"):
            super().log_message(format, *args)


class Server(http.server.ThreadingHTTPServer):
    # On Windows, address reuse lets a second server take a port that is in use,
    # so it is turned off there and a used port is reported.
    allow_reuse_address = sys.platform != "win32"


def make_server(port: int = DEFAULT_PORT, root: Path = WEB_ROOT):
    """The web server, not started. ``port`` 0 picks a free port (used by tests)."""
    handler = partial(Handler, directory=str(root))
    return Server((HOST, port), handler)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python web\\serve.py",
        description="Serve the Bro Traders web client. Press Ctrl+C to stop it.",
    )
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = parser.parse_args(argv)
    try:
        server = make_server(args.port)
    except (OSError, OverflowError) as error:
        print(f"Cannot start the web server: {error}", file=sys.stderr)
        return 1
    with server:
        print(f"Bro Traders web page: http://{HOST}:{server.server_port}  (Ctrl+C to stop)")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass  # Ctrl+C is the normal way to stop
    return 0


if __name__ == "__main__":
    sys.exit(main())
