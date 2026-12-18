"""Read or update the local virtual budget from PowerShell."""

import argparse
import asyncio
import sqlite3
from decimal import Decimal, InvalidOperation

from ..broker import AccountSummary, BrokerError, BrokerEvent, ConnectionState, ConnectionStatus
from ..broker.ibkr import IbkrBroker
from ..common.logs import close_logging
from ..common.settings import SettingsError
from ..common.startup import start
from .models import AccountView
from .service import PortfolioService
from .store import PortfolioError

INITIAL_PNL_TIMEOUT = 3


async def read_account(service: PortfolioService) -> AccountView:
    broker = IbkrBroker(service.settings.connection)
    pnl_ready = asyncio.Event()

    def on_event(event: BrokerEvent) -> None:
        if isinstance(event, AccountSummary) and event.daily_pnl is not None:
            pnl_ready.set()
        service.on_broker_event(event)

    unsubscribe = broker.subscribe(on_event)
    try:
        await broker.connect()
        await broker.account_summary()
        positions = await broker.positions()
        orders = await broker.open_orders()
        executions = await broker.executions()
        try:
            await asyncio.wait_for(pnl_ready.wait(), INITIAL_PNL_TIMEOUT)
        except TimeoutError:
            pass  # A missing P&L stays unknown in the view.
        summary = await broker.account_summary()
        service.sync(summary=summary, executions=executions)
        return service.account_view(
            connection=broker.status, summary=summary, positions=positions, orders=orders,
        )
    finally:
        unsubscribe()
        await broker.disconnect()


def adjustment(text: str) -> Decimal:
    try:
        amount = Decimal(text)
    except InvalidOperation:
        amount = Decimal(0)
    if not amount.is_finite() or not amount:
        raise argparse.ArgumentTypeError("enter a nonzero, finite USD amount")
    return amount


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read or update the virtual budget.")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--live", action="store_true", help="read the paper account from IBKR")
    action.add_argument("--reset", action="store_true", help="reset to the configured starting amount")
    action.add_argument("--adjust", type=adjustment, metavar="USD", help="record a signed adjustment")
    parser.add_argument("--note", default="", help="record a note with a reset or adjustment")
    args = parser.parse_args(argv)

    try:
        settings = start()
        service = PortfolioService.from_settings(settings)
        with service.store:
            if args.live:
                account = asyncio.run(read_account(service))
                print(account.model_dump_json(indent=2))
            else:
                if args.reset:
                    service.reset(args.note)
                elif args.adjust is not None:
                    service.adjust(args.adjust, args.note)
                budget = service.account_view(
                    connection=ConnectionStatus(state=ConnectionState.DISCONNECTED),
                    summary=None, positions=[], orders=[],
                ).budget
                print(f"Virtual budget: {budget.budget_usd} USD")
                print("Used budget and risk require a live account snapshot (--live).")
        return 0
    except SettingsError:
        return 1
    except (BrokerError, PortfolioError, sqlite3.Error) as error:
        parser.exit(1, f"{error}\n")
    finally:
        close_logging()


if __name__ == "__main__":
    raise SystemExit(main())
