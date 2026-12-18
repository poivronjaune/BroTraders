"""FastAPI REST endpoints and streams.

Start the backend with ``python -m brotools.api``.
"""

from .app import HOST, create_app

__all__ = ["HOST", "create_app"]
