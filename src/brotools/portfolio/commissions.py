"""Pre-trade estimates for the configured US commission plan."""

from decimal import ROUND_CEILING, Decimal

from ..common.settings import FixedRates, TieredRates


def estimate_us_commission(
    price_usd: Decimal, quantity: int, rates: FixedRates | TieredRates,
) -> Decimal:
    """Apply the minimum and round up to cents without exceeding the trade-value cap."""
    if quantity == 0:
        return Decimal(0)
    commission = max(
        Decimal(str(rates.per_share_usd)) * quantity, Decimal(str(rates.min_per_order_usd)),
    )
    cap = price_usd * quantity * Decimal(str(rates.max_pct_of_trade)) / 100
    # Cap first so even a very large configured per-share rate is safe to round.
    rounded = min(commission, cap).quantize(Decimal("0.01"), rounding=ROUND_CEILING)
    return min(rounded, cap)
