from decimal import Decimal as D

import pytest

from brotools.broker import (
    BracketRequest, Instrument, InstrumentKind, OrderRequest, OrderType, Side, TimeInForce,
)
from brotools.broker.brackets import paper_bracket


def test_fixed_bracket_stages_parent_and_target_and_transmits_stop_last():
    stock = Instrument(
        symbol="SHOP", broker_id="195014116", currency="USD",
        exchange="NASDAQ", kind=InstrumentKind.STOCK,
    )
    request = BracketRequest(
        entry=OrderRequest(
            instrument=stock, reference="entry-ref", side=Side.BUY,
            quantity=7, order_type=OrderType.LIMIT, limit_price=D("50.25"),
        ),
        stop_loss=OrderRequest(
            instrument=stock, reference="stop-ref", side=Side.SELL,
            quantity=7, order_type=OrderType.STOP, stop_price=D("49.25"),
            time_in_force=TimeInForce.GTC,
        ),
        take_profit=OrderRequest(
            instrument=stock, reference="target-ref", side=Side.SELL,
            quantity=7, order_type=OrderType.LIMIT, limit_price=D("52.25"),
            time_in_force=TimeInForce.GTC,
        ),
    )
    contract, orders = paper_bracket(request, "DU1", iter([41, 42, 43]).__next__)
    assert (contract.conId, contract.exchange, contract.primaryExchange) == (195014116, "SMART", "NASDAQ")
    entry, target, stop = orders
    assert [order.transmit for order in orders] == [False, False, True]
    assert [order.parentId for order in orders] == [0, 41, 41]
    assert [order.orderRef for order in orders] == ["entry-ref", "target-ref", "stop-ref"]
    assert [order.orderType for order in orders] == ["LMT", "LMT", "STP"]
    assert [order.tif for order in orders] == ["DAY", "GTC", "GTC"]
    assert (entry.lmtPrice, target.lmtPrice, stop.auxPrice) == (50.25, 52.25, 49.25)
    assert [(order.action, order.account, order.totalQuantity, order.outsideRth) for order in orders] == [
        ("BUY", "DU1", 7, False), ("SELL", "DU1", 7, False), ("SELL", "DU1", 7, False),
    ]


@pytest.mark.parametrize("distance", [{"trail_amount": D("1.25")}, {"trail_percent": D("2.5")}])
def test_trailing_bracket_transmits_one_attached_exit_and_sets_exactly_one_offset(distance):
    stock = Instrument(
        symbol="SHOP", broker_id="195014116", currency="USD",
        exchange="NASDAQ", kind=InstrumentKind.STOCK,
    )
    bracket = BracketRequest(
        entry=OrderRequest(
            instrument=stock, reference="entry", side=Side.BUY,
            quantity=3, order_type=OrderType.LIMIT, limit_price=D(50),
        ),
        stop_loss=OrderRequest(
            instrument=stock, reference="trail", side=Side.SELL, quantity=3,
            order_type=OrderType.TRAILING_STOP, stop_price=D("48.50"),
            time_in_force=TimeInForce.GTC, **distance,
        ),
    )
    _, (entry, stop) = paper_bracket(bracket, "DU1", iter([51, 52]).__next__)
    assert not entry.transmit and stop.transmit
    assert (stop.parentId, stop.orderType, stop.tif, stop.orderRef) == (51, "TRAIL", "GTC", "trail")
    assert stop.trailStopPrice == D("48.50")
    assert stop.auxPrice == distance.get("trail_amount")
    assert stop.trailingPercent == distance.get("trail_percent")
