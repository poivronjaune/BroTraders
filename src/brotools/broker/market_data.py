"""Read-only market data shared by the broker adapter and scan service."""

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum


class QuoteMode(StrEnum):
    LIVE = "live"
    DELAYED = "delayed"
    FROZEN = "frozen"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class QuoteSide:
    price: Decimal
    received_at: datetime


@dataclass(frozen=True)
class EquityQuote:
    bid: QuoteSide | None
    ask: QuoteSide | None
    mode: QuoteMode
    source: str


@dataclass(frozen=True)
class TradeBar:
    # Daily bars carry the session date; minute bars carry the opening instant.
    starts_at: date | datetime
    close: Decimal | None
    volume: Decimal | None


@dataclass(frozen=True)
class TradeHistory:
    bars: tuple[TradeBar, ...]
    received_at: datetime
    source: str
