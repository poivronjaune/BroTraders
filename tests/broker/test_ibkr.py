"""M1-T1: account type check, failure messages and refused operations.

The behaviour of TWS itself is checked by hand (docs/user/connect.md).
"""

import asyncio
import socket

import pytest

from brotools.broker import AccountType, BrokerError, ConnectionState, OrderError
from brotools.broker.ibkr import IbkrBroker, account_type
from brotools.common.settings import ConnectionSettings


@pytest.mark.parametrize(
    "accounts, expected",
    [
        (["DU1234567"], AccountType.PAPER),
        (["DF123456", "DU1234567"], AccountType.PAPER),
        (["U1234567"], AccountType.LIVE),
        (["DU1234567", "U1234567"], AccountType.LIVE),
        ([], AccountType.UNKNOWN),
    ],
)
def test_only_paper_identifiers_are_paper(accounts, expected):
    assert account_type(accounts) is expected


def closed_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def test_nothing_listening_gives_a_clear_message():
    async def run():
        broker = IbkrBroker(ConnectionSettings(tws_port=closed_port()), timeout=5)
        seen = []
        broker.subscribe(seen.append)
        with pytest.raises(BrokerError, match="TWS at 127.0.0.1"):
            await broker.connect()
        return broker.status, seen

    status, seen = asyncio.run(run())
    assert status.state is ConnectionState.DISCONNECTED
    assert status.message
    assert [event.state for event in seen] == [
        ConnectionState.CONNECTING,
        ConnectionState.DISCONNECTED,
    ]


def test_standalone_orders_and_modification_remain_disabled():
    async def run():
        broker = IbkrBroker(ConnectionSettings())
        for call in (
            broker.place_order(None),
            broker.modify_order("1", None),
        ):
            with pytest.raises(OrderError, match="M2"):
                await call

    asyncio.run(run())


def test_disconnected_paper_bracket_is_refused_before_mapping_or_sending():
    async def run():
        broker = IbkrBroker(ConnectionSettings())
        with pytest.raises(OrderError, match="reviewed IBKR paper account is not connected"):
            await broker.place_bracket(None, account_id="DU1234567")

    asyncio.run(run())


def test_lookup_refuses_a_blank_symbol_before_contacting_tws():
    async def run():
        broker = IbkrBroker(ConnectionSettings())
        with pytest.raises(BrokerError, match="requires a valid exact symbol"):
            await broker.find_instruments("   ")

    asyncio.run(run())


class Library:
    """The little of ``ib_async.IB`` that connecting and disconnecting use."""

    class Event(list):
        def __iadd__(self, handler):
            self.append(handler)
            return self

    def __init__(self):
        self.disconnectedEvent = self.Event()
        self.errorEvent = self.Event()

    async def connectAsync(self, *args, **kwargs):
        pass

    def managedAccounts(self):
        return ["DU1234567"]

    def disconnect(self):
        for handler in self.disconnectedEvent:
            handler()


def test_only_an_unwanted_disconnect_is_reported_as_lost():
    async def run():
        library = Library()
        broker = IbkrBroker(ConnectionSettings(), ib=library)
        seen = []
        broker.subscribe(seen.append)

        await broker.connect()
        await broker.disconnect()
        assert seen[-1].state is ConnectionState.DISCONNECTED
        assert not any(event.message for event in seen)

        await broker.connect()
        library.disconnect()  # TWS closes the connection
        assert "was lost" in broker.status.message

    asyncio.run(run())
