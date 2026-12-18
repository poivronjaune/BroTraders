"""Verify stock and ETF instrument identities from IBKR contract details."""

from collections.abc import Iterable

from decimal import Decimal

from ib_async import ContractDetails, PriceIncrement as IbPriceIncrement

from .interface import BrokerError
from .models import Instrument, InstrumentKind, PriceIncrement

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


def smart_market_rule(details: Iterable[ContractDetails], instrument: Instrument) -> int:
    """Use the rule paired with SMART, not the rule for a direct-routed venue."""
    rule_ids = set()
    for row in details:
        contract = row.contract
        if (
            contract is None or str(contract.conId) != instrument.broker_id
            or contract.primaryExchange.strip().upper() != instrument.exchange
            or contract.currency.upper() != instrument.currency
        ):
            continue
        exchanges = row.validExchanges.split(",")
        rules = row.marketRuleIds.split(",")
        if len(exchanges) != len(rules):
            continue
        for exchange, rule in zip(exchanges, rules, strict=True):
            if exchange.strip().upper() == "SMART" and rule.strip().isdigit():
                rule_ids.add(int(rule))
    if len(rule_ids) != 1:
        raise BrokerError("IBKR did not provide an unambiguous SMART price rule")
    return rule_ids.pop()


def convert_price_increments(rows: Iterable[IbPriceIncrement]) -> tuple[PriceIncrement, ...]:
    by_edge = {}
    for row in rows:
        rule = PriceIncrement(
            lower_edge=Decimal(str(row.lowEdge)), increment=Decimal(str(row.increment)),
        )
        if by_edge.setdefault(rule.lower_edge, rule) != rule:
            raise BrokerError("IBKR returned conflicting price increments")
    if not by_edge:
        raise BrokerError("IBKR did not return any price increments")
    return tuple(by_edge[edge] for edge in sorted(by_edge))
