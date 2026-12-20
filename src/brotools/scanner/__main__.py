"""Run a read-only watchlist scan against the configured IBKR paper connection."""

import argparse
import asyncio
import sys
from pathlib import Path

from pydantic import ValidationError

from ..broker import BrokerError
from ..broker.ibkr import IbkrBroker
from ..calendar import RealClock
from ..common.settings import DEFAULT_PATH, SettingsError, load_settings
from .models import ScanOutcome, ScanProfile
from .service import WatchlistScanner


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--settings", type=Path, default=DEFAULT_PATH)
    parser.add_argument("--check-catalog", action="store_true", help="also check IBKR scanner parameters")
    parser.add_argument("profile", type=Path, help="JSON watchlist and scan criteria")
    args = parser.parse_args(argv)

    async def run() -> int:
        settings = load_settings(args.settings)
        profile = ScanProfile.model_validate_json(args.profile.read_text(encoding="utf-8"))
        clock = RealClock()
        broker = IbkrBroker(settings.connection, clock=clock)
        catalog_failed = False
        await broker.connect()
        try:
            if args.check_catalog:
                try:
                    catalog = await broker.scanner_parameters()
                    print(f"IBKR scanner parameters received ({len(catalog)} characters).", file=sys.stderr)
                except BrokerError as error:
                    print(error, file=sys.stderr)
                    catalog_failed = True
            result = await WatchlistScanner(broker, clock).run(profile)
            print(result.model_dump_json(indent=2))
            return 2 if catalog_failed or any(
                candidate.outcome is ScanOutcome.UNAVAILABLE for candidate in result.candidates
            ) else 0
        finally:
            await broker.disconnect()

    try:
        return asyncio.run(run())
    except (OSError, SettingsError, BrokerError, ValidationError) as error:
        parser.exit(1, f"{error}\n")
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
