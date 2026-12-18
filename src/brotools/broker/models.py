"""Broker data: instruments, account, positions, orders and executions (M0-T4).

These types are the platform's own. No ``ib_async`` type appears here, so the
rest of the platform does not depend on which broker is behind the interface.

Money, prices and quantities are ``Decimal``. An adapter that receives floats
converts them with ``Decimal(str(value))``. Every time carries a time zone.
"""

from decimal import Decimal
from enum import StrEnum
from typing import Annotated

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

Text = Annotated[str, Field(min_length=1)]
Currency = Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
Price = Annotated[Decimal, Field(gt=0)]
Quantity = Annotated[Decimal, Field(gt=0)]
FilledQuantity = Annotated[Decimal, Field(ge=0)]
Shares = Annotated[int, Field(gt=0)]  # orders sent by the platform: whole shares
INSTRUMENT_SYMBOL_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9 .-]{0,31}$"


class _Model(BaseModel):
    model_config = ConfigDict(
        strict=True, extra="forbid", frozen=True, allow_inf_nan=False
    )


class AccountType(StrEnum):
    PAPER = "paper"
    LIVE = "live"
    SIMULATED = "simulated"
    UNKNOWN = "unknown"


class ConnectionState(StrEnum):
    DISCONNECTED = "disconnected"
    CONNECTING = "connecting"
    CONNECTED = "connected"


class InstrumentKind(StrEnum):
    STOCK = "stock"
    ETF = "etf"
    OTHER = "other"  # held in the account but not traded by the platform


class Side(StrEnum):
    BUY = "buy"
    SELL = "sell"


class OrderType(StrEnum):
    MARKET = "market"
    LIMIT = "limit"
    STOP = "stop"
    STOP_LIMIT = "stop_limit"
    TRAILING_STOP = "trailing_stop"
    OTHER = "other"  # placed outside the platform; cannot be requested


class TimeInForce(StrEnum):
    DAY = "day"
    GTC = "gtc"  # good till cancelled
    GTD = "gtd"  # good till a date and time
    OTHER = "other"  # placed outside the platform; cannot be requested


class OrderStatus(StrEnum):
    PENDING = "pending"  # sent, not yet accepted
    WORKING = "working"  # accepted, may be partly filled
    PENDING_CANCEL = "pending_cancel"
    FILLED = "filled"
    CANCELLED = "cancelled"
    REJECTED = "rejected"
    INACTIVE = "inactive"  # held by the broker and not working

    @property
    def is_done(self) -> bool:
        """True when the order can no longer fill."""
        return self in (self.FILLED, self.CANCELLED, self.REJECTED)


class Instrument(_Model):
    symbol: Text
    currency: Currency
    kind: InstrumentKind
    # Listing exchange. Needed, for example, by the Canadian marketplace block.
    exchange: Text | None = None
    # The broker's own identifier. Other modules store it but do not read it.
    broker_id: Text | None = None


class PriceIncrement(_Model):
    """Price grid from this inclusive lower edge up to the next edge."""

    lower_edge: Annotated[Decimal, Field(ge=0)]
    increment: Price


class ConnectionStatus(_Model):
    state: ConnectionState
    account_type: AccountType = AccountType.UNKNOWN
    account_id: Text | None = None
    message: str | None = None


class CurrencyBalance(_Model):
    currency: Currency
    cash: Decimal
    rate_to_base: Price  # 1 unit of this currency, in the base currency


class AccountSummary(_Model):
    """Totals are in the base currency of the account."""

    account_id: Text
    base_currency: Currency
    net_liquidation: Decimal
    total_cash: Decimal
    buying_power: Decimal
    daily_pnl: Decimal | None = None  # today's profit and loss, if known
    daily_pnl_as_of: AwareDatetime | None = None  # receipt of the live P&L update
    balances: tuple[CurrencyBalance, ...] = ()
    as_of: AwareDatetime


class Position(_Model):
    """Amounts are in the currency of the instrument. Unknown values are None."""

    instrument: Instrument
    quantity: Decimal  # negative for a short position
    average_cost: Decimal
    market_price: Price | None = None
    market_value: Decimal | None = None
    unrealized_pnl: Decimal | None = None
    realized_pnl: Decimal | None = None

    @model_validator(mode="after")
    def not_empty(self):
        if self.quantity == 0:
            raise ValueError("a position cannot have a quantity of zero")
        return self


class OrderRequest(_Model):
    """An order the platform wants to place."""

    # The platform's own unique reference, kept with the order at the broker.
    # It links orders to approvals and journal entries after a restart.
    reference: Text
    instrument: Instrument
    side: Side
    quantity: Shares
    order_type: OrderType
    limit_price: Price | None = None
    stop_price: Price | None = None  # for a trailing stop: optional first stop
    trail_amount: Price | None = None
    trail_percent: Annotated[Decimal, Field(gt=0, lt=100)] | None = None
    time_in_force: TimeInForce = TimeInForce.DAY
    good_till: AwareDatetime | None = None
    outside_regular_hours: bool = False

    @model_validator(mode="after")
    def consistent(self):
        kind = self.order_type
        if kind is OrderType.OTHER or self.time_in_force is TimeInForce.OTHER:
            raise ValueError("'other' orders cannot be requested")
        if self.instrument.kind is InstrumentKind.OTHER:
            raise ValueError("only stocks and ETFs can be ordered")

        needs_limit = kind in (OrderType.LIMIT, OrderType.STOP_LIMIT)
        if needs_limit != (self.limit_price is not None):
            raise ValueError(
                "limit_price is required for limit and stop-limit orders only"
            )
        needs_stop = kind in (OrderType.STOP, OrderType.STOP_LIMIT)
        if needs_stop and self.stop_price is None:
            raise ValueError("stop_price is required for stop and stop-limit orders")
        if kind in (OrderType.MARKET, OrderType.LIMIT) and self.stop_price is not None:
            raise ValueError("market and limit orders have no stop_price")

        trails = (self.trail_amount is not None) + (self.trail_percent is not None)
        if kind is OrderType.TRAILING_STOP and trails != 1:
            raise ValueError(
                "a trailing stop needs trail_amount or trail_percent, not both"
            )
        if kind is not OrderType.TRAILING_STOP and trails:
            raise ValueError("only a trailing stop has a trail amount or percent")

        if (self.time_in_force is TimeInForce.GTD) != (self.good_till is not None):
            raise ValueError("good_till is required for GTD orders only")
        return self


class BracketRequest(_Model):
    """An entry with its protective stop and, optionally, a profit target.

    The stop is mandatory. The target is left out for a trailing stop exit.
    """

    entry: OrderRequest
    stop_loss: OrderRequest
    take_profit: OrderRequest | None = None

    @model_validator(mode="after")
    def consistent(self):
        entry, stop, target = self.entry, self.stop_loss, self.take_profit
        if stop.order_type not in (
            OrderType.STOP,
            OrderType.STOP_LIMIT,
            OrderType.TRAILING_STOP,
        ):
            raise ValueError("stop_loss must be a stop or trailing stop order")
        if target is not None and target.order_type is not OrderType.LIMIT:
            raise ValueError("take_profit must be a limit order")

        exits = [order for order in (stop, target) if order is not None]
        for order in exits:
            if order.instrument != entry.instrument:
                raise ValueError("all orders of a bracket use the same instrument")
            if order.quantity != entry.quantity:
                raise ValueError("all orders of a bracket have the same quantity")
            if order.side is entry.side:
                raise ValueError("exit orders are on the opposite side of the entry")
        references = [order.reference for order in (entry, *exits)]
        if len(set(references)) != len(references):
            raise ValueError("each order of a bracket needs its own reference")

        # Prices must be on the right side. A buy is long: stop below, target above.
        direction = 1 if entry.side is Side.BUY else -1
        # The trigger of a stop entry, else the limit. A market entry has neither.
        entry_price = entry.stop_price or entry.limit_price
        stop_price = stop.stop_price
        target_price = target.limit_price if target else None
        pairs = [
            (stop_price, entry_price, "the stop is on the wrong side of the entry"),
            (entry_price, target_price, "the target is on the wrong side of the entry"),
            (stop_price, target_price, "the stop and target are the wrong way round"),
        ]
        for low, high, message in pairs:
            if low is not None and high is not None and (high - low) * direction <= 0:
                raise ValueError(message)
        return self


class Order(_Model):
    """An order as the broker reports it, including orders placed by hand."""

    broker_order_id: Text
    instrument: Instrument
    side: Side
    quantity: Quantity
    order_type: OrderType
    status: OrderStatus
    time_in_force: TimeInForce = TimeInForce.DAY
    reference: Text | None = None  # None for orders placed outside the platform
    parent_id: Text | None = None  # set on the exit orders of a bracket
    oca_group: Text | None = None  # mutually exclusive orders
    limit_price: Price | None = None
    stop_price: Price | None = None
    trail_amount: Price | None = None
    trail_percent: Price | None = None
    filled_quantity: FilledQuantity = Decimal(0)
    filled_quantity_known: bool = True
    average_fill_price: Price | None = None
    message: str | None = None  # for example the reason for a rejection
    updated_at: AwareDatetime
    durable_order_id: Text | None = None  # stable across broker connections


class Commission(_Model):
    execution_id: Text
    amount: Decimal  # negative for a rebate
    currency: Currency
    realized_pnl: Decimal | None = None


class Execution(_Model):
    """One fill. The commission can arrive after the fill."""

    execution_id: Text
    broker_order_id: Text
    instrument: Instrument
    side: Side
    quantity: Quantity
    price: Price
    time: AwareDatetime
    reference: Text | None = None
    commission: Commission | None = None
    correction_group: str | None = None
    revision: int = 0
    durable_order_id: Text | None = None
