"""History of settings changes (M0-T3).

``settings_history.jsonl`` holds one change per line and is only appended to.
``settings_last.json`` holds the values last recorded, to compare against.

Show the history from the command line::

    python -m brotools.common.history
"""

import argparse
import json
import logging
import os
import sys
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from ..calendar import Clock, RealClock
from .logs import LOG_FOLDER
from .settings import DEFAULT_PATH, Settings, load_settings, save_settings

HISTORY_NAME = "settings_history.jsonl"
LAST_NAME = "settings_last.json"

# Where a change came from.
FROM_FILE = "file"  # the file was edited by hand
FROM_PLATFORM = "platform"  # saved by the platform

log = logging.getLogger("brotools.common.history")


@dataclass(frozen=True)
class Change:
    time: str  # when it was recorded, ISO 8601 in UTC
    setting: str
    old: Any  # None when the setting had not been recorded before
    new: Any
    source: str


def _flatten(values: dict, prefix: str = "") -> dict[str, Any]:
    flat = {}
    for name, value in values.items():
        if isinstance(value, dict):
            flat |= _flatten(value, f"{prefix}{name}.")
        else:
            flat[f"{prefix}{name}"] = value
    return flat


def _read_last(path: Path) -> dict[str, Any]:
    try:
        values = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(values, dict):
            return values
    except FileNotFoundError:
        return {}
    except ValueError:
        pass
    log.warning("%s is damaged. All settings are recorded again.", path)
    return {}


def record_changes(
    settings: Settings,
    folder: Path = LOG_FOLDER,
    source: str = FROM_FILE,
    clock: Clock | None = None,
) -> list[Change]:
    """Record what differs from the last recorded values and return it.

    The first time, every setting is recorded, with no old value.
    """
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    last_path = folder / LAST_NAME
    before = _read_last(last_path)
    after = _flatten(settings.model_dump())
    time = (clock or RealClock()).now().isoformat(timespec="seconds")
    changes = [
        Change(time, name, before.get(name), value, source)
        for name, value in after.items()
        if name not in before or before[name] != value
    ]
    if not changes:
        return []

    # History first: if the program stops in between, a change is recorded
    # twice rather than lost.
    with (folder / HISTORY_NAME).open("a+b") as file:
        if file.tell():
            file.seek(-1, os.SEEK_END)
            if file.read(1) != b"\n":  # an earlier write was cut short
                file.write(b"\n")
        for change in changes:
            file.write((json.dumps(asdict(change)) + "\n").encode())
    temporary = last_path.with_suffix(".tmp")
    temporary.write_text(json.dumps(after, indent=2), encoding="utf-8")
    os.replace(temporary, last_path)
    return changes


def read_history(folder: Path = LOG_FOLDER) -> list[Change]:
    """All recorded changes, oldest first."""
    path = Path(folder) / HISTORY_NAME
    if not path.exists():
        return []
    changes = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        try:
            changes.append(Change(**json.loads(line)))
        except (ValueError, TypeError):
            log.warning("%s line %d is damaged and was skipped", path, number)
    return changes


def save_and_record(
    settings: Settings,
    path: Path = DEFAULT_PATH,
    folder: Path = LOG_FOLDER,
    clock: Clock | None = None,
) -> list[Change]:
    """Save settings from within the platform and record the changes.

    Use this in place of ``save_settings`` so that no change goes unrecorded.
    """
    # Record edits made by hand first, so they are not credited to the platform.
    # This also refuses to overwrite a file that is currently invalid.
    record_changes(load_settings(path), folder, FROM_FILE, clock)
    save_settings(settings, path)
    changes = record_changes(load_settings(path), folder, FROM_PLATFORM, clock)
    for change in changes:
        log_change(change)
    return changes


def log_change(change: Change) -> None:
    log.info(
        "Setting changed (%s): %s from %s to %s",
        change.source,
        change.setting,
        json.dumps(change.old),
        json.dumps(change.new),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m brotools.common.history",
        description="Show the history of settings changes.",
    )
    parser.add_argument("--logs", type=Path, default=LOG_FOLDER)
    parser.add_argument("--last", type=int, default=30, help="how many to show")
    args = parser.parse_args(argv)

    changes = read_history(args.logs)
    if not changes:
        print("No settings history yet. Run: python -m brotools.common.startup")
        return 0
    shown = changes[-max(args.last, 1) :]
    print(f"Showing {len(shown)} of {len(changes)} changes, oldest first.\n")
    for change in shown:
        local = datetime.fromisoformat(change.time).astimezone()
        old = "(not recorded)" if change.old is None else json.dumps(change.old)
        print(
            f"{local:%Y-%m-%d %H:%M:%S}  {change.setting}: "
            f"{old} -> {json.dumps(change.new)}  [{change.source}]"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
