"""Import historical minute bars or move a legacy database."""

import argparse
import json
import sqlite3
import sys
from pathlib import Path

from ..common.settings import DEFAULT_PATH, SettingsError, load_settings
from .historical import DATABASE_NAME, HistoricalStore
from .migrate import move_legacy_database


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--settings", type=Path, default=DEFAULT_PATH)
    commands = parser.add_subparsers(dest="command", required=True)
    importer = commands.add_parser("import", help="import local monthly CSVs")
    importer.add_argument("--source", type=Path, help="source folder (defaults to data.folder)")
    importer.add_argument("--progress", action="store_true", help="print a progress line every 25 files")
    migrate = commands.add_parser("migrate", help="move canonical bars out of a closed legacy database")
    migrate.add_argument("--from-db", type=Path, required=True)
    args = parser.parse_args(argv)

    def report(issue: dict) -> None:
        print(json.dumps(issue), file=sys.stderr)

    def progress(completed: int, total: int) -> None:
        if completed % 25 == 0 or completed == total:
            print(f"Processed {completed}/{total} CSV files", flush=True)

    try:
        settings = load_settings(args.settings)
        path = settings.data.historical_path / DATABASE_NAME
        if args.command == "migrate":
            count = move_legacy_database(args.from_db, path)
            print(f"Moved {count:,} canonical bars to {path}")
            return 0
        with HistoricalStore(path) as store:
            summary = store.import_folder(
                args.source or settings.data.path, report, progress if args.progress else None,
            )
    except (OSError, SettingsError, ValueError, sqlite3.Error) as error:
        parser.exit(1, f"{error}\n")
    except KeyboardInterrupt:
        parser.exit(130, "Interrupted. Completed file imports are saved.\n")

    print(f"Import {summary.status} ({path})")
    print(f"Files: {summary.files} ({summary.files - summary.failed} read, {summary.failed} failed)")
    print(f"Rows: {summary.rows:,} ({summary.added:,} bars added, {summary.identical:,} identical copies, "
          f"{summary.conflicts:,} conflicts, {summary.rejected:,} rejected)")
    if summary.first_day is not None:
        print(f"Trading dates read: {summary.first_day} through {summary.last_day}")
    if summary.status == "partial":
        return 2
    return int(summary.status == "failed")


if __name__ == "__main__":
    raise SystemExit(main())
