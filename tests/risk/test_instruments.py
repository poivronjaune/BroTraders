"""M2-T1 listing eligibility uses the qualified listing, not ticker or currency."""

import pytest

from brotools.broker import Instrument, InstrumentKind
from brotools.risk.instruments import listing_block_reason


@pytest.mark.parametrize(
    "exchange, broker_id, kind, expected",
    [
        ("NASDAQ", "1", InstrumentKind.STOCK, None),
        ("ARCA", "2", InstrumentKind.ETF, None),
        ("TSE", "3", InstrumentKind.STOCK, "not a supported US primary listing"),
        (None, "4", InstrumentKind.STOCK, "did not verify"),
        ("NYSE", None, InstrumentKind.STOCK, "did not verify"),
        ("NYSE", "5", InstrumentKind.OTHER, "Only stocks and ETFs"),
    ],
)
def test_listing_scope(exchange, broker_id, kind, expected):
    instrument = Instrument(
        symbol="EXAMPLE", currency="USD", kind=kind, exchange=exchange, broker_id=broker_id,
    )
    reason = listing_block_reason(instrument)
    if expected is None:
        assert reason is None
    else:
        assert reason is not None and expected in reason
