"""Validated scan criteria, qualified watchlist references and scan results."""

from decimal import Decimal
from enum import StrEnum
from typing import Annotated

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator

from ..broker.models import INSTRUMENT_SYMBOL_PATTERN, Instrument, InstrumentKind

Symbol = Annotated[str, Field(pattern=INSTRUMENT_SYMBOL_PATTERN)]
ContractId = Annotated[str, Field(pattern=r"^[1-9][0-9]{0,9}$")]
NonNegative = Annotated[Decimal, Field(ge=0)]
Price = Annotated[Decimal, Field(gt=0)]


class ScanModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


class WatchlistEntry(ScanModel):
    symbol: Symbol
    broker_id: ContractId | None = None

    @field_validator("symbol", mode="before")
    @classmethod
    def normalize_symbol(cls, value: object) -> object:
        return value.strip().upper() if isinstance(value, str) else value


class ScanProfile(ScanModel):
    watchlist: Annotated[tuple[WatchlistEntry, ...], Field(min_length=1, max_length=50)]
    excluded_symbols: frozenset[Symbol] = frozenset()
    excluded_contracts: frozenset[ContractId] = frozenset()
    instrument_kind: InstrumentKind | None = None
    min_price: Price | None = None
    max_price: Price | None = None
    min_gap_pct: Decimal | None = None
    min_average_daily_volume: NonNegative | None = None
    average_daily_sessions: Annotated[int, Field(strict=True, ge=1, le=60)] = 20
    min_premarket_volume: NonNegative | None = None
    max_spread_pct: NonNegative | None = None
    max_quote_age_seconds: Annotated[int, Field(strict=True, ge=1, le=60)] = 15

    @field_validator("excluded_symbols", mode="before")
    @classmethod
    def normalize_exclusions(cls, value: object) -> object:
        if isinstance(value, (list, tuple, set, frozenset)):
            return [WatchlistEntry.normalize_symbol(symbol) for symbol in value]
        return value

    @model_validator(mode="after")
    def validate_filters(self) -> "ScanProfile":
        if self.instrument_kind is InstrumentKind.OTHER:
            raise ValueError("Select stock, ETF or both")
        if self.min_price is not None and self.max_price is not None and self.min_price > self.max_price:
            raise ValueError("Minimum price cannot exceed maximum price")
        return self


class DataStatus(StrEnum):
    AVAILABLE = "available"
    MISSING = "missing"
    PARTIAL = "partial"
    STALE = "stale"
    DELAYED = "delayed"
    FROZEN = "frozen"
    UNKNOWN = "unknown"


class Measurement(ScanModel):
    status: DataStatus
    value: Decimal | None = None
    as_of: AwareDatetime | None = None
    source: str | None = None
    reason: str | None = None


class ScanOutcome(StrEnum):
    MATCHED = "matched"
    REJECTED = "rejected"
    UNAVAILABLE = "unavailable"


class CandidateResult(ScanModel):
    requested: WatchlistEntry
    instrument: Instrument | None = None
    outcome: ScanOutcome
    reasons: tuple[str, ...] = ()
    measurements: dict[str, Measurement] = Field(default_factory=dict)


class ScanResult(ScanModel):
    started_at: AwareDatetime
    completed_at: AwareDatetime
    candidates: tuple[CandidateResult, ...]
