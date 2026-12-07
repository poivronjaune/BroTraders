"""The IBKR connection through TWS or IB Gateway (M1-T1).

This is the only part of the platform that uses ``ib_async``. Connecting reads
nothing from the account but its identifier, which must be a paper account
(PRD 5). Account data arrives in M1-T2 and orders in M2.
"""

import asyncio
import logging
from collections.abc import Callable

from ib_async import IB, StartupFetch

from ..common.settings import ConnectionSettings
from .interface import Broker, BrokerError, Listener, OrderError
from .models import AccountType, ConnectionState, ConnectionStatus

TIMEOUT_SECONDS = 10

# Messages from TWS about its own connection to IBKR's servers.
SERVER_LOST = 1100
SERVER_RESTORED = (1101, 1102)
CLIENT_ID_IN_USE = 326

SERVER_LOST_MESSAGE = (
    "TWS or IB Gateway has lost its connection to IBKR. Data may be out of date"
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
    ):
        self._settings = settings
        self._timeout = timeout
        self._ib = ib or IB()
        self._listeners: list[Listener] = []
        self._status = ConnectionStatus(state=ConnectionState.DISCONNECTED)
        self._lock = asyncio.Lock()
        self._refusal = ""  # what TWS said while refusing a connection
        self._ib.disconnectedEvent += self._on_disconnected
        self._ib.errorEvent += self._on_error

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
            return self._status

    async def disconnect(self) -> None:
        # The status first, so that this is not reported as a lost connection.
        self._set(ConnectionState.DISCONNECTED)
        await self._close()

    def subscribe(self, listener: Listener) -> Callable[[], None]:
        self._listeners.append(listener)

        def unsubscribe() -> None:
            if listener in self._listeners:
                self._listeners.remove(listener)

        return unsubscribe

    # Not built yet

    async def account_summary(self):
        raise BrokerError("Reading the account arrives in M1-T2")

    async def positions(self):
        raise BrokerError("Reading positions arrives in M1-T2")

    async def open_orders(self):
        raise BrokerError("Reading orders arrives in M1-T2")

    async def executions(self):
        raise BrokerError("Reading fills arrives in M1-T2")

    async def find_instruments(self, symbol):
        raise BrokerError("Instrument search arrives in M2")

    async def place_order(self, request):
        raise OrderError("Orders arrive in M2")

    async def place_bracket(self, request):
        raise OrderError("Orders arrive in M2")

    async def modify_order(self, broker_order_id, request):
        raise OrderError("Orders arrive in M2")

    async def cancel_order(self, broker_order_id):
        raise OrderError("Orders arrive in M2")

    # Internal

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

    def _set(self, state: ConnectionState, **values) -> None:
        self._publish(ConnectionStatus(state=state, **values))

    def _update(self, **values) -> None:
        self._publish(self._status.model_copy(update=values))

    def _publish(self, status: ConnectionStatus) -> None:
        if status == self._status:
            return
        self._status = status
        for listener in list(self._listeners):
            try:
                listener(status)
            except Exception:
                log.exception("A broker event listener failed")
