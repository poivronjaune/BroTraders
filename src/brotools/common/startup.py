"""What happens each time the platform starts (M0-T3).

The backend (``python -m brotools.api``) calls :func:`start`. The same checks
can also be run on their own::

    python -m brotools.common.startup
"""

import argparse
import logging
import sys
from pathlib import Path

from .. import __version__
from ..calendar import Clock
from .history import log_change, record_changes
from .logs import LOG_FOLDER, close_logging, setup_logging
from .settings import (
    DEFAULT_PATH,
    Settings,
    SettingsError,
    check_warnings,
    load_settings,
)

# Named in full: run with "python -m", __name__ is "__main__", which is outside the
# "brotools" logger and would not reach the log file.
log = logging.getLogger("brotools.common.startup")


def start(
    settings_path: Path = DEFAULT_PATH,
    log_folder: Path = LOG_FOLDER,
    clock: Clock | None = None,
    *,
    simulated: bool = False,
) -> Settings:
    """Start logging, load settings, record changes and report warnings.

    Raises ``SettingsError`` (after logging it) if the settings are invalid.
    """
    settings_path = Path(settings_path)
    setup_logging(log_folder)
    log.info("BroTraders %s starting", __version__)
    try:
        settings = load_settings(settings_path)
    except SettingsError as error:
        log.error("%s", error)
        raise
    setup_logging(log_folder, settings.log.level)
    if not settings_path.exists():
        init_command = "python -m brotools.common.settings --init"
        if settings_path != DEFAULT_PATH:
            init_command += f' --file "{settings_path}"'
        log.info(
            "No settings file at %s; using built-in defaults. "
            "Run %s to create the local file, then edit it as needed.",
            settings_path, init_command,
        )

    changes = record_changes(settings, log_folder, clock=clock)
    # The first record holds every setting: say so in one line.
    if changes and all(change.old is None for change in changes):
        log.info("Recorded %d settings in the history", len(changes))
    else:
        for change in changes:
            log_change(change)

    for warning in check_warnings(settings):
        log.warning("%s", warning.message)
    log.info("Account mode: %s", "simulated" if simulated else settings.account.mode)
    return settings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m brotools.common.startup",
        description="Run the BroTraders start-up checks.",
    )
    parser.add_argument("--file", type=Path, default=DEFAULT_PATH)
    parser.add_argument("--logs", type=Path, default=LOG_FOLDER)
    args = parser.parse_args(argv)
    try:
        start(args.file, args.logs)
    except SettingsError:
        return 1  # already logged
    except OSError as error:
        print(f"Cannot write the log or history: {error}", file=sys.stderr)
        return 1
    finally:
        close_logging()
    return 0


if __name__ == "__main__":
    sys.exit(main())
