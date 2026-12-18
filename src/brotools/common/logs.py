"""The application log (M0-T3).

Modules log with ``logging.getLogger(__name__)``. :func:`setup_logging` sends
those messages to ``LOGS/brotools.log`` and to the screen.
"""

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from .settings import PROJECT_ROOT

LOG_FOLDER = PROJECT_ROOT / "LOGS"
LOG_NAME = "brotools.log"
MAX_BYTES = 1_000_000  # then the file is renamed and a new one started
OLD_FILES = 5

_handlers: list[logging.Handler] = []


def setup_logging(folder: Path = LOG_FOLDER, level: str = "info") -> Path:
    """Start logging to ``folder``. Calling it again replaces the setup."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / LOG_NAME
    to_file = RotatingFileHandler(
        path, maxBytes=MAX_BYTES, backupCount=OLD_FILES, encoding="utf-8"
    )
    close_logging()
    formatter = logging.Formatter(
        "%(asctime)s %(levelname)-7s %(name)s: %(message)s", "%Y-%m-%d %H:%M:%S%z"
    )
    logger = logging.getLogger("brotools")
    logger.setLevel(level.upper())
    for handler in (to_file, logging.StreamHandler()):
        handler.setFormatter(formatter)
        logger.addHandler(handler)
        _handlers.append(handler)
    return path


def close_logging() -> None:
    """Close the log file. Windows cannot delete or rename an open file."""
    logger = logging.getLogger("brotools")
    while _handlers:
        handler = _handlers.pop()
        logger.removeHandler(handler)
        handler.close()
    logger.setLevel(logging.NOTSET)
