"""FX helpers for converting broker amounts to USD (M1-T3).

Rates come from the broker account summary. The summary reports each
non-base balance with ``rate_to_base`` meaning 1 unit of that currency in
base-currency units. Conversions are Decimal-exact and return ``None`` when a
required rate is missing or invalid, so callers can surface uncertainty instead
of guessing.
"""

from decimal import Decimal

from brotools.broker.models import AccountSummary

USD = "USD"


def _rate_to_base(code: str, summary: AccountSummary) -> Decimal | None:
    if code == summary.base_currency:
        return Decimal(1)
    return next(
        (balance.rate_to_base for balance in summary.balances if balance.currency == code),
        None,
    )


def rate_to_usd(code: str, summary: AccountSummary) -> Decimal | None:
    """Return how many USD one unit of ``code`` is worth.

    Divide the number of base-currency units per source unit by the number
    of base-currency units per US dollar. Return None if either rate is missing.
    """
    if code == USD:
        return Decimal(1)
    source = _rate_to_base(code, summary)
    usd = _rate_to_base(USD, summary)
    return source / usd if source is not None and usd is not None else None
