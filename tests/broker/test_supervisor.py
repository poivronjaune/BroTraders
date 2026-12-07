"""M1-T1: connecting is retried until it works, and stops when asked."""

import asyncio

from brotools.broker import BrokerError, ConnectionState, ConnectionStatus
from brotools.broker.supervisor import ConnectionSupervisor


class Link:
    """Only the connection part of a broker, which is all the supervisor uses."""

    def __init__(self, failures: int = 0):
        self.failures = failures
        self.attempts = 0
        self.status = ConnectionStatus(state=ConnectionState.DISCONNECTED)
        self.listeners = []

    def set(self, state, message=None):
        self.status = ConnectionStatus(state=state, message=message)
        for listener in list(self.listeners):
            listener(self.status)

    async def connect(self):
        self.attempts += 1
        if self.attempts <= self.failures:
            raise BrokerError("TWS is not running")
        self.set(ConnectionState.CONNECTED)
        return self.status

    async def disconnect(self):
        self.set(ConnectionState.DISCONNECTED)

    def subscribe(self, listener):
        self.listeners.append(listener)
        return lambda: self.listeners.remove(listener)


async def settle():
    for _ in range(50):
        await asyncio.sleep(0)


def supervised(failures=0):
    waits = []

    async def sleep(seconds):
        waits.append(seconds)
        await asyncio.sleep(0)

    link = Link(failures)
    return link, ConnectionSupervisor(link, 7, sleep), waits


def test_retries_until_connected_and_reports_a_reason_once(caplog):
    async def run():
        link, supervisor, waits = supervised(failures=3)
        supervisor.start()
        supervisor.start()  # a second start changes nothing
        await settle()
        assert link.status.state is ConnectionState.CONNECTED
        assert link.attempts == 4
        assert waits == [7, 7, 7]
        await supervisor.stop()

    asyncio.run(run())
    assert caplog.text.count("TWS is not running") == 1


def test_reconnects_after_a_lost_connection():
    async def run():
        link, supervisor, waits = supervised()
        supervisor.start()
        await settle()
        link.set(ConnectionState.DISCONNECTED, "lost")
        await settle()
        assert link.status.state is ConnectionState.CONNECTED
        assert link.attempts == 2
        assert waits == [7]
        await supervisor.stop()

    asyncio.run(run())


def test_stop_disconnects_and_ends_the_retries():
    async def run():
        link, supervisor, _ = supervised(failures=10**9)
        supervisor.start()
        await settle()
        await supervisor.stop()
        attempts = link.attempts
        await settle()
        assert link.attempts == attempts
        assert not supervisor.running
        assert link.listeners == []
        assert link.status.state is ConnectionState.DISCONNECTED

    asyncio.run(run())
