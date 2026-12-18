"""M0-T4: broker data validation and independence from ib_async."""

import subprocess
import sys
from datetime import UTC, datetime
from decimal import Decimal as D

import pytest
from pydantic import ValidationError

from brotools import broker as b

NOW = datetime(2026, 12, 7, 15, 0, tzinfo=UTC)
STOCK = b.Instrument(symbol="ABC", currency="USD", kind=b.InstrumentKind.STOCK)


def order(**changes) -> b.OrderRequest:
    values = {
        "reference": "r1",
        "instrument": STOCK,
        "side": b.Side.BUY,
        "quantity": 100,
        "order_type": b.OrderType.MARKET,
    }
    return b.OrderRequest(**(values | changes))


def long_bracket(**changes) -> b.BracketRequest:
    parts = {
        "entry": order(
            order_type=b.OrderType.STOP_LIMIT,
            stop_price=D("10.00"),
            limit_price=D("10.05"),
        ),
        "stop_loss": order(
            reference="r2",
            side=b.Side.SELL,
            order_type=b.OrderType.STOP,
            stop_price=D("9.50"),
        ),
        "take_profit": order(
            reference="r3",
            side=b.Side.SELL,
            order_type=b.OrderType.LIMIT,
            limit_price=D("11.00"),
        ),
    }
    return b.BracketRequest(**(parts | changes))


@pytest.mark.parametrize(
    "changes",
    [
        {},
        {"order_type": b.OrderType.LIMIT, "limit_price": D("10")},
        {"order_type": b.OrderType.STOP, "stop_price": D("10")},
        {"order_type": b.OrderType.TRAILING_STOP, "trail_amount": D("0.5")},
        {"order_type": b.OrderType.TRAILING_STOP, "trail_percent": D("2"),
         "stop_price": D("9")},
        {"time_in_force": b.TimeInForce.GTD, "good_till": NOW},
    ],
)
def test_valid_orders(changes):
    assert order(**changes)


@pytest.mark.parametrize(
    "changes",
    [
        {"quantity": 0},
        {"quantity": -5},
        {"quantity": 1.5},
        {"reference": ""},
        {"order_type": b.OrderType.OTHER},
        {"time_in_force": b.TimeInForce.OTHER},
        {"order_type": b.OrderType.LIMIT},
        {"order_type": b.OrderType.LIMIT, "limit_price": D("0")},
        {"order_type": b.OrderType.LIMIT, "limit_price": 10.0},  # float
        {"order_type": b.OrderType.LIMIT, "limit_price": D("NaN")},
        {"limit_price": D("10")},  # market order with a limit
        {"stop_price": D("10")},  # market order with a stop
        {"order_type": b.OrderType.STOP},
        {"order_type": b.OrderType.TRAILING_STOP},
        {"order_type": b.OrderType.TRAILING_STOP, "trail_amount": D("1"),
         "trail_percent": D("1")},
        {"trail_amount": D("1")},
        {"time_in_force": b.TimeInForce.GTD},
        {"good_till": NOW},
        {"time_in_force": b.TimeInForce.GTD, "good_till": datetime(2026, 1, 1)},
        {"instrument": b.Instrument(
            symbol="XYZ", currency="USD", kind=b.InstrumentKind.OTHER)},
    ],
)
def test_invalid_orders(changes):
    with pytest.raises(ValidationError):
        order(**changes)


def test_valid_brackets():
    assert long_bracket()
    # A trailing stop exit has no target.
    trailing = order(
        reference="r2",
        side=b.Side.SELL,
        order_type=b.OrderType.TRAILING_STOP,
        trail_percent=D("3"),
    )
    assert long_bracket(stop_loss=trailing, take_profit=None)


def test_valid_short_bracket():
    assert b.BracketRequest(
        entry=order(side=b.Side.SELL, order_type=b.OrderType.LIMIT,
                    limit_price=D("10")),
        stop_loss=order(reference="r2", order_type=b.OrderType.STOP,
                        stop_price=D("10.50")),
        take_profit=order(reference="r3", order_type=b.OrderType.LIMIT,
                          limit_price=D("9")),
    )


def exit_order(**changes) -> b.OrderRequest:
    values = {
        "reference": "r2",
        "side": b.Side.SELL,
        "order_type": b.OrderType.STOP,
        "stop_price": D("9.50"),
    }
    return order(**(values | changes))


@pytest.mark.parametrize(
    "stop, message",
    [
        (exit_order(stop_price=D("10.00")), "stop is on the wrong side"),
        (exit_order(side=b.Side.BUY), "opposite side"),
        (exit_order(quantity=50), "same quantity"),
        (exit_order(reference="r1"), "own reference"),
        (exit_order(instrument=b.Instrument(
            symbol="XYZ", currency="USD", kind=b.InstrumentKind.STOCK)),
         "same instrument"),
        (exit_order(order_type=b.OrderType.MARKET, stop_price=None),
         "must be a stop"),
    ],
)
def test_invalid_stop_in_bracket(stop, message):
    with pytest.raises(ValidationError, match=message):
        long_bracket(stop_loss=stop)


def test_target_below_entry_is_rejected():
    low = order(reference="r3", side=b.Side.SELL, order_type=b.OrderType.LIMIT,
                limit_price=D("9.90"))
    with pytest.raises(ValidationError, match="target is on the wrong side"):
        long_bracket(take_profit=low)


def test_market_entry_still_checks_stop_against_target():
    high_stop = exit_order(stop_price=D("12"))
    with pytest.raises(ValidationError, match="wrong way round"):
        long_bracket(entry=order(), stop_loss=high_stop)


def test_bracket_cannot_be_made_without_a_stop():
    with pytest.raises(ValidationError):
        b.BracketRequest(entry=order())


def test_orders_placed_by_hand_can_be_reported():
    manual = b.Order(
        broker_order_id="7",
        instrument=b.Instrument(
            symbol="XYZ", currency="CAD", kind=b.InstrumentKind.OTHER),
        side=b.Side.SELL,
        quantity=D("0.5"),
        order_type=b.OrderType.OTHER,
        status=b.OrderStatus.WORKING,
        updated_at=NOW,
    )
    assert manual.reference is None
    assert not manual.status.is_done


def test_done_statuses():
    done = {status for status in b.OrderStatus if status.is_done}
    assert done == {
        b.OrderStatus.FILLED, b.OrderStatus.CANCELLED, b.OrderStatus.REJECTED
    }


def test_account_and_positions():
    summary = b.AccountSummary(
        account_id="A1",
        base_currency="CAD",
        net_liquidation=D("7000"),
        total_cash=D("7000"),
        buying_power=D("7000"),
        balances=(b.CurrencyBalance(
            currency="USD", cash=D("-10"), rate_to_base=D("1.4")),),
        as_of=NOW,
    )
    assert summary.balances[0].cash == D("-10")
    assert summary.daily_pnl is None  # unknown is not reported as zero
    short = b.Position(instrument=STOCK, quantity=D("-10"), average_cost=D("5"))
    assert short.market_price is None
    with pytest.raises(ValidationError, match="zero"):
        b.Position(instrument=STOCK, quantity=D("0"), average_cost=D("5"))


def test_data_cannot_be_changed_in_place():
    with pytest.raises(ValidationError):
        STOCK.symbol = "OTHER"


def test_broker_cannot_be_used_without_an_implementation():
    with pytest.raises(TypeError):
        b.Broker()


def test_interface_does_not_load_ib_async():
    code = (
        "import sys, brotools.broker, brotools.calendar\n"
        "sys.exit('ib_async' in sys.modules)"
    )
    assert subprocess.run([sys.executable, "-c", code]).returncode == 0
