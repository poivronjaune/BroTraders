from decimal import Decimal as D

from brotools.broker import (
    BracketRequest, Instrument, InstrumentKind, OrderRequest, OrderType, Side, TimeInForce,
)
from brotools.broker.brackets import fixed_bracket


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
    contract, orders = fixed_bracket(request, "DU1", iter([41, 42, 43]).__next__)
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
