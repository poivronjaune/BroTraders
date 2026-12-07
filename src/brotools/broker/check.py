"""Test the connection to TWS or IB Gateway (M1-T1).

    python -m brotools.broker.check            one attempt
    python -m brotools.broker.check --watch    stay connected until Ctrl+C

It uses the connection settings, reads only the account identifier and places
no order.
"""

import argparse
import asyncio
import logging
import sys
from pathlib import Path

from ..common.logs import LOG_FOLDER, close_logging
from ..common.settings import DEFAULT_PATH, Settings, SettingsError
from ..common.startup import start
from .ibkr import IbkrBroker
from .interface import BrokerError
from .supervisor import ConnectionSupervisor


async def check_once(broker: IbkrBroker) -> int:
    print(f"Connecting to {broker.address} ...")
    try:
        status = await broker.connect()
    except BrokerError as error:
        print(f"Failed. {error}")
        return 1
    print(f"Connected to {status.account_type.value} account {status.account_id}")
    await broker.disconnect()
    print("Disconnected")
    return 0


async def watch(broker: IbkrBroker, retry_seconds: float) -> None:
    supervisor = ConnectionSupervisor(broker, retry_seconds)
    print(f"Keeping a connection to {broker.address}. Press Ctrl+C to stop.")
    supervisor.start()
    try:
        await asyncio.Event().wait()  # until Ctrl+C cancels this
    finally:
        await supervisor.stop()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m brotools.broker.check",
        description="Test the connection to TWS or IB Gateway.",
    )
    parser.add_argument("--watch", action="store_true", help="stay connected")
    parser.add_argument(
        "--verbose", action="store_true", help="also show ib_async's messages"
    )
    parser.add_argument("--file", type=Path, default=DEFAULT_PATH)
    parser.add_argument("--logs", type=Path, default=LOG_FOLDER)
    args = parser.parse_args(argv)

    library = logging.getLogger("ib_async")
    if args.verbose:
        logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")
    else:
        # Our own messages say what failed.
        library.addHandler(logging.NullHandler())
        library.propagate = False

    try:
        settings: Settings = start(args.file, args.logs)
        connection = settings.connection

        async def run() -> int:
            # Created here: ib_async belongs to the running event loop.
            broker = IbkrBroker(connection)
            if args.watch:
                await watch(broker, connection.retry_seconds)
                return 0
            return await check_once(broker)

        return asyncio.run(run())
    except SettingsError:
        return 1  # already logged
    except KeyboardInterrupt:
        print("Stopped")
        return 0
    finally:
        close_logging()


if __name__ == "__main__":
    sys.exit(main())
