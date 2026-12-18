"""Verify stock and ETF instrument identities from IBKR contract details."""

from collections.abc import Iterable

from ib_async import ContractDetails

from .interface import BrokerError
from .models import Instrument, InstrumentKind

EQUITY_TYPES = {"STK", "ETF"}  # IBKR normally reports ETFs as STK.


def qualified_stocks(details: Iterable[ContractDetails], symbol: str) -> list[Instrument]:
    """Keep one verified identity per contract ID, including cross-listings."""
    listings: dict[int, Instrument] = {}
    for row in details:
        contract = row.contract
        if (
            contract is None
            or contract.secType not in EQUITY_TYPES
            or symbol not in (contract.symbol.upper(), contract.localSymbol.upper())
        ):
            continue
        currency = contract.currency.strip().upper()
        if (
            contract.conId <= 0 or len(currency) != 3
            or not currency.isascii() or not currency.isalpha()
        ):
            raise BrokerError(f"IBKR returned incomplete contract details for {symbol}")
        is_etf = contract.secType == "ETF" or row.stockType.strip().upper() == "ETF"
        primary = contract.primaryExchange.strip().upper()
        instrument = Instrument(
            symbol=contract.symbol or contract.localSymbol,
            currency=currency,
            kind=InstrumentKind.ETF if is_etf else InstrumentKind.STOCK,
            # `exchange` is the requested routing venue; only primaryExchange
            # can establish a listing. SMART is a route, even if echoed here.
            exchange=primary if primary and primary != "SMART" else None,
            broker_id=str(contract.conId),
        )
        if listings.setdefault(contract.conId, instrument) != instrument:
            raise BrokerError(
                f"IBKR returned conflicting details for {symbol} contract {contract.conId}"
            )
    return list(listings.values())
