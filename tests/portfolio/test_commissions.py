from decimal import Decimal as D

import pytest

from brotools.common.settings import FixedRates, TieredRates
from brotools.portfolio.commissions import estimate_us_commission


@pytest.mark.parametrize(
    "rates, price, quantity, expected",
    [
        (FixedRates(), "50", 1, "0.50"),  # cap beats minimum
        (FixedRates(), "50", 10, "1.00"),
        (FixedRates(), "50", 201, "1.01"),  # per-share amount rounds up
        (FixedRates(), "0.20", 1, "0.002"),  # rounding must not exceed the cap
        (TieredRates(), "50", 10, "0.35"),
        (TieredRates(), "50", 101, "0.36"),
    ],
)
def test_us_fee_estimate_at_minimum_cap_and_per_share_rate(rates, price, quantity, expected):
    assert estimate_us_commission(D(price), quantity, rates) == D(expected)
