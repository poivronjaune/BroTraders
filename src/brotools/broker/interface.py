"""The operations every broker provides (M0-T4).

The IBKR connection (M1) and the simulated broker (M3) implement this class.
Only the ``trading`` module may place, change or cancel orders, and only after
the ``risk`` module has accepted them (PRD 4.1).
"""

from abc import ABC, abstractmethod
from collections.abc import Callable

from .models import (
    AccountSummary,
    BracketRequest,
    Commission,
    ConnectionStatus,
    Execution,
    Instrument,
    Order,
    OrderRequest,
    Position,
    PriceIncrement,
)

# What a listener receives. Account and position changes arrive as events too,
# so the web page can update without polling the broker.
BrokerEvent = ConnectionStatus | AccountSummary | Position | Order | Execution | Commission

Listener = Callable[[BrokerEvent], None]


class BrokerError(Exception):
    """A broker operation failed."""


class NotConnectedError(BrokerError):
    """The operation needs a connection."""


class OrderError(BrokerError):
    """An order could not be placed, changed or cancelled."""


class OrderNotSentError(OrderError):
    """The adapter refused the command before it attempted any order write."""


class Broker(ABC):
    # Connection

    @abstractmethod
    async def connect(self) -> ConnectionStatus: ...

    @abstractmethod
    async def disconnect(self) -> None:
        """Close the connection. Orders held at the broker are not cancelled."""

    @property
    @abstractmethod
    def status(self) -> ConnectionStatus: ...

    # Queries

    @abstractmethod
    async def account_summary(self) -> AccountSummary: ...

    @abstractmethod
    async def positions(self) -> list[Position]: ...

    @abstractmethod
    async def open_orders(self) -> list[Order]:
        """All orders that are not done, including those placed by hand."""

    @abstractmethod
    async def completed_orders(self) -> list[Order]:
        """Explicit terminal orders that the broker can still report."""

    @abstractmethod
    async def executions(self) -> list[Execution]:
        """Recent fills. How far back depends on the broker."""

    @abstractmethod
    async def find_instruments(self, symbol: str) -> list[Instrument]:
        """Qualified exact-symbol stocks and ETFs, possibly on several exchanges.

        Return a stable broker ID for each listing and leave its exchange unknown
        if the broker cannot verify the primary listing venue.
        """

    @abstractmethod
    async def price_increments(self, instrument: Instrument) -> tuple[PriceIncrement, ...]:
        """Price increments for the qualified instrument and intended routing."""

    # Commands. Returning does not mean filled: follow the events.

    @abstractmethod
    async def place_order(self, request: OrderRequest) -> Order: ...

    @abstractmethod
    async def place_bracket(self, request: BracketRequest, *, account_id: str) -> list[Order]:
        """Place all parts together: the entry first, then the exits.

        No part may be able to fill before the whole bracket is in place.
        """

    @abstractmethod
    async def modify_order(
        self, broker_order_id: str, request: OrderRequest
    ) -> Order: ...

    @abstractmethod
    async def cancel_order(self, order: Order, *, account_id: str) -> None:
        """Ask to cancel an unchanged, unfilled entry. It can still fill until reported done."""

    # Events

    @abstractmethod
    def subscribe(self, listener: Listener) -> Callable[[], None]:
        """Call ``listener`` for each event. Returns a function that unsubscribes."""
