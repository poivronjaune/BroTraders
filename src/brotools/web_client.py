"""Console entry point for the source tree's static web server."""

import runpy

from .common.settings import PROJECT_ROOT


def main() -> int:
    server = PROJECT_ROOT / "web" / "serve.py"
    if not server.is_file():
        raise SystemExit("Frontend files not found. Install BroTraders in editable mode from the repository.")
    return runpy.run_path(str(server))["main"]()
