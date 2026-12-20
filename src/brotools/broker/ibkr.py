"""The IBKR connection through TWS or IB Gateway.

This is the only part of the platform that uses ``ib_async``. It reads account
data only after the account is known to be a paper account (PRD 5). Order
commands remain disabled during M2-T1.
"""

import asyncio
import logging
import re
import time
from collections.abc import Callable
from datetime import datetime
from typing import Any

from ib_async import IB, AccountValue, Contract, StartupFetch

from ..calendar import Clock, RealClock
from ..common.settings import ConnectionSettings
from . import account as convert
from .brackets import paper_bracket, unchanged_unfilled_entry
from .instruments import convert_price_increments, qualified_stocks, smart_market_rule
from .interface import Broker, BrokerError, Listener, NotConnectedError, OrderError, OrderNotSentError
from .market_data import EquityQuote, TradeHistory
from .models import (
    INSTRUMENT_SYMBOL_PATTERN,
    AccountSummary,
    AccountType,
    BracketRequest,
    ConnectionState,
    ConnectionStatus,
    Execution,
    Instrument,
    Order,
    Position,
    PriceIncrement,
)
from .scan_data import read_quote, read_trade_history, scan_contract

TIMEOUT_SECONDS = 10
SCAN_HISTORY_INTERVAL = 15  # Leave capacity below IBKR's historical pacing limit.

# Messages from TWS about its own connection to IBKR's servers.
SERVER_LOST = 1100
SERVER_RESTORED = (1101, 1102)
CLIENT_ID_IN_USE = 326
ACCOUNT_TOTALS = {"NetLiquidation", "TotalCashValue", "BuyingPower"}

SERVER_LOST_MESSAGE = (
    "TWS or IB Gateway has lost its connection to IBKR. Data may be out of date"
)

# Summary tags that are worth waking listeners for.
SUMMARY_TAGS = frozenset(
    {
        "NetLiquidation", "TotalCashValue", "BuyingPower", "CashBalance",
        "ExchangeRate", "RealizedPnL", "UnrealizedPnL",
    }
)

log = logging.getLogger(__name__)


def account_type(accounts: list[str]) -> AccountType:
    """IBKR paper account identifiers start with D, for example DU1234567.

    Every account of the login must be a paper account.
    """
    if not accounts:
        return AccountType.UNKNOWN
    if all(account.startswith("D") for account in accounts):
        return AccountType.PAPER
    return AccountType.LIVE


class IbkrBroker(Broker):
    def __init__(
        self,
        settings: ConnectionSettings,
        ib: IB | None = None,
        timeout: float = TIMEOUT_SECONDS,
        clock: Clock | None = None,
    ):
        self._settings = settings
        self._timeout = timeout
        self._clock = clock or RealClock()
        self._ib = ib or IB()
        self._listeners: list[Listener] = []
        self._status = ConnectionStatus(state=ConnectionState.DISCONNECTED)
        self._lock = asyncio.Lock()
        self._scan_quote_lock = asyncio.Lock()
        self._scan_history_lock = asyncio.Lock()
        self._next_scan_history = 0.0
        self._refusal = ""  # what TWS said while refusing a connection

        # Caches of live data, all keyed by IBKR's own identifiers.
        self._account_rows: dict[tuple[str, str, str], AccountValue] = {}
        self._prices: dict[int, Any] = {}  # PortfolioItem by conId
        self._pnl_single: dict[int, Any] = {}  # PnLSingle by conId
        self._account_task: asyncio.Future | None = None
        self._feeds_started = False
        self._last_summary_event = 0.0
        self._daily_pnl_at: datetime | None = None

        self._ib.disconnectedEvent += self._on_disconnected
        self._ib.errorEvent += self._on_error
        self._listen("accountSummaryEvent", self._on_account_value)
        self._listen("accountValueEvent", self._on_account_value)
        self._listen("positionEvent", self._on_position)
        self._listen("updatePortfolioEvent", self._on_portfolio)
        self._listen("pnlEvent", self._on_pnl)
        self._listen("pnlSingleEvent", self._on_pnl_single)
        self._listen("openOrderEvent", self._on_trade)
        self._listen("orderStatusEvent", self._on_trade)
        self._listen("execDetailsEvent", self._on_exec_details)
        self._listen("commissionReportEvent", self._on_commission)

    @property
    def address(self) -> str:
        names = {"tws": "TWS", "gateway": "IB Gateway"}
        name = names[self._settings.application]
        return f"{name} at {self._settings.host}:{self._settings.port}"

    @property
    def status(self) -> ConnectionStatus:
        return self._status

    async def connect(self) -> ConnectionStatus:
        async with self._lock:
            if self._status.state is ConnectionState.CONNECTED:
                return self._status
            self._refusal = ""
            self._set(ConnectionState.CONNECTING)
            try:
                await self._ib.connectAsync(
                    self._settings.host,
                    self._settings.port,
                    clientId=self._settings.client_id,
                    timeout=self._timeout,
                    # Read nothing before the account is known to be paper.
                    fetchFields=StartupFetch(0),
                )
                accounts = self._ib.managedAccounts()
            except asyncio.CancelledError:
                self._ib.disconnect()
                self._set(ConnectionState.DISCONNECTED)
                raise
            except Exception as error:
                await self._fail(self._explain(error))

            kind = account_type(accounts)
            if kind is not AccountType.PAPER:
                await self._fail(self._refused(kind), kind)
            self._set(
                ConnectionState.CONNECTED, account_type=kind, account_id=accounts[0]
            )
            # Only now, after the paper check, read account data.
            try:
                await self._start_feeds()
            except Exception:
                log.exception("Could not start account data subscriptions")
            return self._status

    async def disconnect(self) -> None:
        # The status first, so that this is not reported as a lost connection.
        account = self._status.account_id
        self._set(ConnectionState.DISCONNECTED)
        try:
            if account and isinstance(self._ib, IB) and self._ib.isConnected():
                for entry in self._ib.pnlSingle(account):
                    self._ib.cancelPnLSingle(entry.account, entry.modelCode, entry.conId)
                for entry in self._ib.pnl(account):
                    self._ib.cancelPnL(entry.account, entry.modelCode)
        finally:
            self._stop_feeds()
            await self._close()

    def subscribe(self, listener: Listener) -> Callable[[], None]:
        self._listeners.append(listener)

        def unsubscribe() -> None:
            if listener in self._listeners:
                self._listeners.remove(listener)

        return unsubscribe

    # Queries

    async def account_summary(self) -> AccountSummary:
        account = self._require_connection()
        await self._start_feeds()

        values = list(await self._summary_values(account))
        updates = self._cached_values(account)
        if not updates and hasattr(self._ib, "accountValues"):
            # The account-update stream can take a moment after connecting.
            for _ in range(20):
                await asyncio.sleep(0.05)
                updates = self._cached_values(account)
                if updates:
                    break
        values.extend(updates)
        if not ACCOUNT_TOTALS <= {
            value.tag for value in values
            if value.account == account and convert.optional_decimal(value.value) is not None
        }:
            raise BrokerError("IBKR has not returned all account totals")
        for value in values:
            self._cache_value(value)

        pnls = self._subscribed("pnl", account)
        try:
            result = convert.account_summary(values, account, pnls[0] if pnls else None, self._clock)
            return result.model_copy(update={"daily_pnl_as_of": self._daily_pnl_at})
        except (ValueError, ArithmeticError) as error:
            raise BrokerError("IBKR returned unreadable account totals") from error

    async def positions(self) -> list[Position]:
        account = self._require_connection()
        try:
            await self._ib.reqPositionsAsync()
            rows = list(self._ib.positions(account))
            items = list(self._ib.portfolio(account))
        except Exception as error:
            raise BrokerError(f"Cannot read positions: {error}") from error

        for item in items:
            con_id = item.contract.conId
            if con_id:
                self._prices[con_id] = item
        for row in rows:
            con_id = row.contract.conId
            if con_id and con_id not in self._pnl_single:
                method = getattr(self._ib, "reqPnLSingle", None)
                if callable(method):
                    try:
                        method(account, "", con_id)
                    except Exception:
                        log.debug("No per-position PnL for %s", con_id, exc_info=True)

        prices = {item.contract.conId: item for item in items}
        result = []
        for row in rows:
            if not row.position:
                continue
            con_id = row.contract.conId
            try:
                result.append(
                    convert.position(
                        row,
                        prices.get(con_id) or self._prices.get(con_id),
                        self._pnl_single.get(con_id),
                    )
                )
            except (ValueError, ArithmeticError) as error:
                raise BrokerError("IBKR returned an unreadable position") from error
        return result

    async def open_orders(self) -> list[Order]:
        account = self._require_connection()
        try:
            # all, not just this client: orders entered by hand must be visible.
            trades = await self._ib.reqAllOpenOrdersAsync()
        except Exception as error:
            raise BrokerError(f"Cannot read open orders: {error}") from error

        open_trades = [
            trade for trade in trades
            if not trade.isDone() and trade.order.account in ("", account)
        ]
        parent_ids = {
            (trade.order.clientId, trade.order.orderId): convert.order_id(trade.order)
            for trade in open_trades if trade.order.orderId
        }
        orders: dict[str, Order] = {}
        for trade in open_trades:
            try:
                found = convert.order(trade)
            except (ValueError, ArithmeticError) as error:
                raise BrokerError("IBKR returned an unreadable open order") from error
            source = trade.order
            if source.parentId and not source.parentPermId:
                parent = parent_ids.get((source.clientId, source.parentId))
                if parent is not None:
                    found = found.model_copy(update={"parent_id": parent})
            orders.setdefault(found.broker_order_id, found)
        return list(orders.values())

    async def completed_orders(self) -> list[Order]:
        account = self._require_connection()
        try:
            trades = await self._ib.reqCompletedOrdersAsync(apiOnly=False)
        except Exception as error:
            raise BrokerError(f"Cannot read completed orders: {error}") from error
        orders = []
        for trade in trades:
            if trade.order.account != account:
                continue
            try:
                order = convert.order(trade, self._clock)
            except (ValueError, ArithmeticError):
                log.warning("Ignoring an unreadable completed order", exc_info=True)
                continue
            if order.status.is_done and (order.durable_order_id or order.reference):
                orders.append(order)
        return orders

    async def executions(self) -> list[Execution]:
        account = self._require_connection()
        try:
            fills = await self._ib.reqExecutionsAsync()
        except Exception as error:
            raise BrokerError(f"Cannot read fills: {error}") from error

        executions: dict[str, Execution] = {}
        for fill in fills:
            if fill.execution.acctNumber != account:
                continue
            try:
                found = convert.execution(fill)
            except (ValueError, ArithmeticError) as error:
                log.warning("Ignoring an unreadable fill: %s", error)
                continue
            # A repeated or corrected execId must never count twice.
            executions.setdefault(found.execution_id, found)
        return list(executions.values())

    async def find_instruments(self, symbol: str) -> list[Instrument]:
        symbol = symbol.strip().upper()
        if not re.fullmatch(INSTRUMENT_SYMBOL_PATTERN, symbol):
            raise BrokerError("Instrument lookup requires a valid exact symbol")
        self._require_connection()
        status = self.status
        if status.account_type is not AccountType.PAPER or status.message:
            raise NotConnectedError(status.message or "A paper account is required for lookup")
        try:
            async with asyncio.timeout(self._timeout):
                # Leave currency unset so IBKR can return both the US and
                # non-US listings available through SMART.
                details = await self._ib.reqContractDetailsAsync(
                    Contract(symbol=symbol, secType="STK", exchange="SMART"),
                )
        except TimeoutError as error:
            raise BrokerError(f"IBKR instrument lookup for {symbol} timed out") from error
        except Exception as error:
            raise BrokerError(f"Cannot look up {symbol} in IBKR: {error}") from error

        if self.status is not status:
            raise NotConnectedError("The IBKR connection changed during lookup; try again")
        return qualified_stocks(details, symbol)

    def _scan_connection(self) -> ConnectionStatus:
        self._require_connection()
        status = self.status
        if status.account_type is not AccountType.PAPER or status.message:
            raise NotConnectedError(status.message or "A paper account is required for scan data")
        return status

    async def scanner_parameters(self) -> str:
        """Read the advertised catalog for capability verification."""
        status = self._scan_connection()
        try:
            async with asyncio.timeout(self._timeout):
                catalog = await self._ib.reqScannerParametersAsync()
        except Exception as error:
            raise BrokerError(f"Cannot read IBKR scanner parameters: {error or type(error).__name__}") from error
        if self._scan_connection() is not status:
            raise NotConnectedError("The IBKR connection changed while reading the catalog")
        if not catalog:
            raise BrokerError("IBKR returned no scanner parameters")
        return catalog

    async def scan_quote(self, instrument: Instrument) -> EquityQuote:
        async with self._scan_quote_lock:
            status = self._scan_connection()
            try:
                quote = await read_quote(self._ib, scan_contract(instrument), min(self._timeout, 5))
            except Exception as error:
                raise BrokerError(f"Cannot read IBKR quote: {error}") from error
            if self._scan_connection() is not status:
                raise NotConnectedError("The IBKR connection changed during the quote request")
            return quote

    async def scan_history(
        self, instrument: Instrument, end_at: datetime, days: int, *, daily: bool,
    ) -> TradeHistory:
        async with self._scan_history_lock:
            status = self._scan_connection()
            await asyncio.sleep(max(0, self._next_scan_history - time.monotonic()))
            if self._scan_connection() is not status:
                raise NotConnectedError("The IBKR connection changed before the history request")
            contract = scan_contract(instrument)
            self._next_scan_history = time.monotonic() + SCAN_HISTORY_INTERVAL
            try:
                bars = await read_trade_history(
                    self._ib, contract, end_at, days, daily=daily, timeout=self._timeout,
                )
            except Exception as error:
                raise BrokerError(f"Cannot read IBKR trade bars: {error}") from error
            if self._scan_connection() is not status:
                raise NotConnectedError("The IBKR connection changed during the history request")
            if not bars:
                raise BrokerError("IBKR returned no trade bars (unavailable, refused or timed out)")
            source = "IBKR regular-session daily TRADES" if daily else "IBKR extended-hours minute TRADES"
            return TradeHistory(bars, self._clock.now(), source)

    async def price_increments(self, instrument: Instrument) -> tuple[PriceIncrement, ...]:
        self._require_connection()
        status = self.status
        if status.account_type is not AccountType.PAPER or status.message:
            raise NotConnectedError(status.message or "A paper account is required for lookup")
        if not instrument.broker_id or not instrument.broker_id.isascii() or not instrument.broker_id.isdigit():
            raise BrokerError("A qualified IBKR contract ID is required for price increments")
        try:
            async with asyncio.timeout(self._timeout):
                details = await self._ib.reqContractDetailsAsync(
                    Contract(conId=int(instrument.broker_id), exchange="SMART"),
                )
                if self.status is not status:
                    raise NotConnectedError("The IBKR connection changed during price lookup")
                rule_id = smart_market_rule(details, instrument)
                rows = await self._ib.reqMarketRuleAsync(rule_id)
                if self.status is not status:
                    raise NotConnectedError("The IBKR connection changed during price lookup")
                return convert_price_increments(rows or ())
        except BrokerError:
            raise
        except TimeoutError as error:
            raise BrokerError("IBKR price-increment lookup timed out") from error
        except Exception as error:
            raise BrokerError(f"Cannot read IBKR price increments: {error}") from error

    # Commands. Returning does not mean filled: follow the events.

    async def place_order(self, request):
        raise OrderError("Orders arrive in M2")

    async def place_bracket(self, request: BracketRequest, *, account_id: str) -> list[Order]:
        self._require_paper_writer(account_id)
        try:
            contract, legs = paper_bracket(request, account_id, self._ib.client.getReqId)
        except (ValueError, ConnectionError) as error:
            raise OrderNotSentError(f"Could not stage the bracket: {error}") from error
        orders = []
        try:
            # No await between legs. References already exist in the durable claim.
            for leg in legs:
                orders.append(convert.order(self._ib.placeOrder(contract, leg), self._clock))
        except Exception as error:
            # Even the first failing call may have put bytes on the socket.
            raise OrderError(f"IBKR bracket transmission could not be confirmed: {error}") from error
        return orders

    async def modify_order(self, broker_order_id, request):
        raise OrderError("Orders arrive in M2")

    async def cancel_order(self, order: Order, *, account_id: str) -> None:
        self._require_paper_writer(account_id)
        if not order.durable_order_id:
            raise OrderNotSentError("The entry has no permanent IBKR order ID")
        matches = [
            trade for trade in self._ib.openTrades()
            if str(trade.order.permId) == order.durable_order_id and trade.order.account == account_id
            and trade.order.clientId == self._settings.client_id and trade.order.orderId != 0
        ]
        if len(matches) != 1:
            raise OrderNotSentError("This entry is not bound to this IBKR client; review it in TWS")
        try:
            current = convert.order(matches[0], self._clock)
            if not unchanged_unfilled_entry(order, current):
                raise OrderNotSentError("The order changed or may have filled; review it in TWS")
            self._ib.cancelOrder(matches[0].order)
        except OrderError:
            raise
        except Exception as error:
            raise OrderError(f"Could not confirm that IBKR received the cancellation: {error}") from error

    def _require_paper_writer(self, account_id: str) -> None:
        status = self.status
        if (
            status.state is not ConnectionState.CONNECTED or status.message
            or status.account_type is not AccountType.PAPER or status.account_id != account_id
            or not account_id.startswith("D") or not self._ib.isConnected()
        ):
            raise OrderNotSentError("The reviewed IBKR paper account is not connected")
        accounts = self._ib.managedAccounts()
        if account_type(accounts) is not AccountType.PAPER or account_id not in accounts:
            raise OrderNotSentError("IBKR did not confirm the reviewed paper account")

    # Internal: connection

    async def _close(self) -> None:
        self._ib.disconnect()
        # Let the closed socket finish before it can be opened again, otherwise
        # its late notice ends the next attempt.
        await asyncio.sleep(0.1)

    async def _fail(self, message: str, kind: AccountType = AccountType.UNKNOWN):
        await self._close()
        self._set(ConnectionState.DISCONNECTED, account_type=kind, message=message)
        raise BrokerError(message)

    def _refused(self, kind: AccountType) -> str:
        if kind is AccountType.UNKNOWN:
            return f"Refused: {self.address} reported no account"
        return (
            f"Refused: {self.address} is not logged in to a paper account. "
            "Log in with your paper trading login"
        )

    def _explain(self, error: Exception) -> str:
        if self._refusal:
            return f"{self.address} refused the connection: {self._refusal}"
        if isinstance(error, TimeoutError):
            return (
                f"No answer from {self.address}. Check that it has finished logging "
                "in, and look for a window asking you to accept the connection"
            )
        if isinstance(error, ConnectionRefusedError):
            return (
                f"Cannot reach {self.address}. Check that it is running, that API "
                "socket clients are enabled and that the port matches"
            )
        return f"Cannot connect to {self.address}: {error or type(error).__name__}"

    def _on_error(self, request_id, code, message, contract=None) -> None:
        if code == CLIENT_ID_IN_USE:
            self._refusal = (
                f"client ID {self._settings.client_id} is already in use. Close the "
                "other program using it, or change connection.client_id"
            )
        elif self._status.state is ConnectionState.CONNECTED:
            if code == SERVER_LOST:
                self._daily_pnl_at = None
                self._update(message=SERVER_LOST_MESSAGE)
            elif code in SERVER_RESTORED:
                self._update(message=None)

    def _on_disconnected(self) -> None:
        # Our own disconnects and failed attempts set the status themselves.
        if self._status.state is ConnectionState.CONNECTED:
            self._set(
                ConnectionState.DISCONNECTED,
                message=f"The connection to {self.address} was lost",
            )
        self._stop_feeds()

    def _set(self, state: ConnectionState, **values) -> None:
        self._publish(ConnectionStatus(state=state, **values))

    def _update(self, **values) -> None:
        self._publish(self._status.model_copy(update=values))

    def _publish(self, status: ConnectionStatus) -> None:
        if status == self._status:
            return
        self._status = status
        self._emit(status)

    # Internal: account data

    def _require_connection(self) -> str:
        if self._status.state is not ConnectionState.CONNECTED:
            raise NotConnectedError(f"Not connected to {self.address}")
        account = self._status.account_id
        if not account:
            raise BrokerError(f"{self.address} reported no account identifier")
        return account

    def _listen(self, name: str, handler: Callable) -> None:
        event = getattr(self._ib, name, None)
        if event is not None:
            event += handler

    def _emit(self, event: object) -> None:
        for listener in list(self._listeners):
            try:
                listener(event)
            except Exception:
                log.exception("A broker event listener failed")

    async def _start_feeds(self) -> None:
        """Start the subscriptions that keep account data up to date."""
        if self._feeds_started:
            return
        account = self._status.account_id
        if not account:
            return
        self._feeds_started = True

        method = getattr(self._ib, "reqAccountSummaryAsync", None)
        if callable(method):
            try:
                await asyncio.wait_for(method(), self._timeout)
            except Exception:
                log.debug("Account summary request failed", exc_info=True)

        # reqAccountUpdatesAsync returns a Future only when its answer has
        # arrived. Do not wait for it: the values stream in as it runs.
        method = getattr(self._ib, "reqAccountUpdatesAsync", None)
        if callable(method):
            try:
                future = method(account)
                if asyncio.isfuture(future):
                    self._account_task = future
                    future.add_done_callback(self._account_done)
                elif asyncio.iscoroutine(future):
                    self._account_task = asyncio.ensure_future(future)
            except Exception:
                log.debug("Account updates subscription failed", exc_info=True)

        method = getattr(self._ib, "reqPnL", None)
        if callable(method):
            try:
                method(account)
            except Exception:
                log.debug("Daily PnL subscription failed", exc_info=True)

    def _account_done(self, task: asyncio.Future) -> None:
        if task.cancelled():
            return
        error = task.exception()
        if error is not None:
            log.debug("Account updates stopped: %s", error)

    def _stop_feeds(self) -> None:
        task, self._account_task = self._account_task, None
        if task is not None and asyncio.isfuture(task) and not task.done():
            task.cancel()
        self._feeds_started = False
        self._account_rows.clear()
        self._prices.clear()
        self._pnl_single.clear()
        self._daily_pnl_at = None

    def _cache_value(self, value: AccountValue) -> None:
        self._account_rows[(value.account, value.tag, value.currency)] = value

    def _cached_values(self, account: str) -> list[AccountValue]:
        return [
            value for (owner, _, _), value in self._account_rows.items()
            if owner in (account, "All", "")
        ]

    async def _summary_values(self, account: str) -> list[AccountValue]:
        method = getattr(self._ib, "accountSummaryAsync", None)
        if callable(method):
            try:
                return list(await method(account))
            except TypeError:
                return list(await method())
            except Exception:
                log.debug("Could not read the account summary", exc_info=True)
        method = getattr(self._ib, "accountSummary", None)
        if callable(method):
            return list(method(account))
        return []

    def _subscribed(self, name: str, account: str) -> list[Any]:
        method = getattr(self._ib, name, None)
        return list(method(account)) if callable(method) else []

    def _emit_summary(self, force: bool = False) -> None:
        account = self._status.account_id
        if not account or self._status.state is not ConnectionState.CONNECTED:
            return
        now = time.monotonic()
        if not force and now - self._last_summary_event < 1.0:
            return
        self._last_summary_event = now
        pnls = self._subscribed("pnl", account)
        try:
            summary = convert.account_summary(
                self._cached_values(account), account, pnls[0] if pnls else None, self._clock,
            )
        except (ValueError, ArithmeticError) as error:
            log.warning("Could not convert an account update: %s", error)
            return
        self._emit(summary.model_copy(update={"daily_pnl_as_of": self._daily_pnl_at}))

    def _emit_position(self, row: Any) -> None:
        if not row.position:
            return
        con_id = row.contract.conId
        try:
            found = convert.position(
                row, self._prices.get(con_id), self._pnl_single.get(con_id)
            )
        except (ValueError, ArithmeticError) as error:
            log.warning("Could not convert a position update: %s", error)
            return
        self._emit(found)

    def _emit_position_for(self, con_id: int) -> None:
        account = self._status.account_id
        if not account:
            return
        for row in self._subscribed("positions", account):
            if row.contract.conId == con_id:
                self._emit_position(row)
                return

    # Internal: live events

    def _on_account_value(self, value: AccountValue) -> None:
        self._cache_value(value)
        if value.tag in SUMMARY_TAGS:
            self._emit_summary()

    def _on_pnl(self, entry: Any) -> None:
        if self._status.message or entry.account != self._status.account_id:
            return
        self._daily_pnl_at = (
            self._clock.now() if convert.optional_decimal(entry.dailyPnL) is not None else None
        )
        self._emit_summary(force=True)

    def _on_pnl_single(self, entry: Any) -> None:
        self._pnl_single[entry.conId] = entry
        self._emit_position_for(entry.conId)

    def _on_position(self, row: Any) -> None:
        self._emit_position(row)

    def _on_portfolio(self, item: Any) -> None:
        self._prices[item.contract.conId] = item
        self._emit_position_for(item.contract.conId)

    def _on_trade(self, trade: Any) -> None:
        if not self._status.account_id or trade.order.account not in ("", self._status.account_id):
            return
        try:
            self._emit(convert.order(trade))
        except (ValueError, ArithmeticError) as error:
            log.warning("Could not convert an order update: %s", error)

    def _on_exec_details(self, trade: Any, fill: Any) -> None:
        if fill.execution.acctNumber != self._status.account_id:
            return
        reference = getattr(getattr(trade, "order", None), "orderRef", None)
        try:
            self._emit(convert.execution(fill, reference))
        except (ValueError, ArithmeticError) as error:
            log.warning("Could not convert a fill: %s", error)

    def _on_commission(self, trade: Any, fill: Any, report: Any) -> None:
        if fill.execution.acctNumber != self._status.account_id:
            return
        try:
            self._emit(convert.commission(fill, report))
        except (ValueError, ArithmeticError) as error:
            log.warning("Could not convert a commission: %s", error)
