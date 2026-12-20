"""Start the backend (M0-T5)::

    python -m brotools.api
"""

import argparse
import sys
from pathlib import Path

import uvicorn

from ..common.logs import LOG_FOLDER, close_logging
from ..common.settings import DEFAULT_PATH, SettingsError
from ..common.startup import start
from .app import HOST, create_app


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m brotools.api",
        description="Start the BroTraders backend. Press Ctrl+C to stop it.",
    )
    parser.add_argument("--file", type=Path, default=DEFAULT_PATH)
    parser.add_argument("--logs", type=Path, default=LOG_FOLDER)
    parser.add_argument("--simulated", action="store_true", help="start without the IBKR paper runtime")
    args = parser.parse_args(argv)
    try:
        settings = start(args.file, args.logs, simulated=args.simulated)
        app = create_app(settings.api, args.file, args.logs, simulated=args.simulated)
        # There is deliberately no option to change the host: this computer only.
        uvicorn.run(
            app,
            host=HOST,
            port=settings.api.port,
            access_log=False,
            proxy_headers=False,
            server_header=False,
            ws="websockets-sansio",
            # On Windows, Proactor can raise WinError 10054 while shutting down
            # a socket that a browser has already reset.
            loop="asyncio:SelectorEventLoop" if sys.platform == "win32" else "auto",
        )
    except SettingsError:
        return 1  # already logged
    except OSError as error:
        print(f"Cannot start the backend: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        pass  # Ctrl+C is the normal way to stop
    finally:
        close_logging()
    return 0


if __name__ == "__main__":
    sys.exit(main())
