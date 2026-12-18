"""Supported instrument scope for M2; independent of portfolio and session checks."""

from ..broker import Instrument, InstrumentKind

# Primary listing codes used by IBKR for the US markets supported in M2.
US_LISTING_EXCHANGES = frozenset({
    "NYSE", "NASDAQ", "ISLAND", "AMEX", "NYSEAMER", "ARCA", "BATS",
})
CANADIAN_LISTING_EXCHANGES = frozenset({
    "TSE", "TSX", "VENTURE", "TSXV", "CSE", "CNSX", "NEO", "NEOE", "OMEGA", "PURE",
})


def listing_block_reason(instrument: Instrument) -> str | None:
    """Explain why a qualified lookup result is outside the M2 listing scope."""
    if instrument.kind not in (InstrumentKind.STOCK, InstrumentKind.ETF):
        return "Only stocks and ETFs are supported"
    if not instrument.broker_id or not instrument.exchange:
        return "IBKR did not verify the contract ID and primary listing exchange"
    if instrument.exchange not in US_LISTING_EXCHANGES:
        return f"{instrument.exchange} is not a supported US primary listing exchange"
    return None
