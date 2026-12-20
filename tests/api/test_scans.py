"""M4-T2: asynchronous paper scans and offline storage through the public API."""

import asyncio
import time
from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

from fastapi.testclient import TestClient

from brotools.api import create_app
from brotools.api.runtime import AccountRuntime
from brotools.broker import BrokerError, Instrument, InstrumentKind
from brotools.broker.market_data import EquityQuote, QuoteMode, QuoteSide
from brotools.broker.models import AccountType, ConnectionState, ConnectionStatus
from brotools.calendar import SimulatedClock
from brotools.common.settings import ApiSettings

BASE = "http://127.0.0.1:8000"
ORIGIN = {"Origin": "http://127.0.0.1:8080"}
NOW = datetime(2026, 12, 7, 14, 30, tzinfo=UTC)


class PaperBroker:
    def __init__(self):
        self.status = ConnectionStatus(state=ConnectionState.DISCONNECTED)
        self.quotes = 0
        self.release = asyncio.Event()

    async def connect(self):
        self.status = ConnectionStatus(
            state=ConnectionState.CONNECTED, account_type=AccountType.PAPER, account_id="DU123",
        )
        return self.status

    async def disconnect(self):
        self.status = ConnectionStatus(state=ConnectionState.DISCONNECTED)

    def subscribe(self, listener):
        return lambda: None

    async def find_instruments(self, symbol):
        if symbol == "SPY":
            raise BrokerError("Quote data unavailable from this source")
        return [Instrument(
            symbol=symbol, kind=InstrumentKind.STOCK, exchange="NASDAQ", currency="USD", broker_id="1",
        )]

    async def scan_quote(self, instrument):
        self.quotes += 1
        await self.release.wait()
        return EquityQuote(QuoteSide(Decimal(99), NOW), QuoteSide(Decimal(101), NOW), QuoteMode.LIVE, "Fixture")


def test_profiles_and_runs_are_saved_independently_of_the_browser(tmp_path, monkeypatch):
    broker = PaperBroker()
    monkeypatch.setattr("brotools.api.runtime.IbkrBroker", lambda *args, **kwargs: broker)

    async def idle(self):
        await asyncio.Event().wait()

    monkeypatch.setattr(AccountRuntime, "run", idle)
    config = tmp_path / "settings.yaml"
    config.write_text("{}", encoding="utf-8")
    kwargs = {"settings_path": config, "portfolio_path": tmp_path / "portfolio.db", "clock": SimulatedClock(NOW)}
    payload = {
        "run_id": str(uuid4()), "label": "Morning",
        "criteria": {"watchlist": [{"symbol": "AAPL"}, {"symbol": "SPY"}], "min_price": "95"},
    }
    url = f"/api/scans/runs/{payload['run_id']}"
    with TestClient(create_app(ApiSettings(), **kwargs), base_url=BASE) as client:
        assert client.post("/api/scans/runs", json=payload).status_code == 403
        assert client.get("/api/scans/runs", headers={"Host": "foreign.example"}).status_code == 400
        assert client.put("/api/scans/watchlist", headers=ORIGIN, json={
            "entries": [{"symbol": "aapl"}], "revision": 0,
        }).json()["revision"] == 1
        assert client.put("/api/scans/watchlist", headers=ORIGIN, json={
            "entries": [], "revision": 0,
        }).status_code == 409
        invalid = client.post("/api/scans/profiles", headers=ORIGIN, json={
            "name": "Invalid", "criteria": payload["criteria"] | {"min_price": 100, "max_price": 95},
        })
        assert invalid.status_code == 422
        preflight = client.options("/api/scans/watchlist", headers=ORIGIN | {
            "Access-Control-Request-Method": "PUT", "Access-Control-Request-Headers": "content-type",
        })
        assert preflight.status_code == 200 and "PUT" in preflight.headers["access-control-allow-methods"]
        profile = client.post("/api/scans/profiles", headers=ORIGIN, json={
            "name": payload["label"], "criteria": payload["criteria"],
        }).json()
        edit_url = f"/api/scans/profiles/{profile['profile_id']}"
        first = client.post("/api/scans/runs", headers=ORIGIN, json=payload)
        assert first.status_code == 202 and first.json()["status"] == "running"
        assert client.get(url).json()["status"] == "running"
        assert client.post("/api/scans/runs", headers=ORIGIN, json=payload).json() == first.json()
        assert client.post("/api/scans/runs", headers=ORIGIN, json=payload | {
            "run_id": str(uuid4()),
        }).status_code == 409
        assert client.post("/api/scans/runs", headers=ORIGIN, json=payload | {
            "label": "Different request",
        }).status_code == 409

        edited = {
            "name": "Morning changed", "revision": 1,
            "criteria": {"watchlist": [{"symbol": "QQQ"}], "min_price": "150"},
        }
        assert client.put(edit_url, headers=ORIGIN, json=edited).json()["revision"] == 2
        assert client.put(edit_url, headers=ORIGIN, json=edited).status_code == 409
        assert client.put("/api/scans/watchlist", headers=ORIGIN, json={
            "entries": [{"symbol": "MSFT"}], "revision": 1,
        }).status_code == 200
        client.portal.call(broker.release.set)
        deadline = time.monotonic() + 5
        while True:
            saved = client.get(url).json()
            if saved["status"] != "running" or time.monotonic() >= deadline:
                break
            time.sleep(0.01)
        assert saved["status"] == "partial"
        assert [row["outcome"] for row in saved["result"]["candidates"]] == ["matched", "unavailable"]
        assert saved["criteria"]["min_price"] == "95"
        assert saved["criteria"]["watchlist"][0]["symbol"] == "AAPL"
        assert len(client.get("/api/scans/runs").json()) == 1
        assert broker.quotes == 1

    with TestClient(create_app(ApiSettings(), **kwargs, simulated=True), base_url=BASE) as offline:
        assert offline.get(url).json() == saved
        assert offline.get("/api/scans/profiles").json()[0]["name"] == "Morning changed"
        assert offline.get("/api/scans/watchlist").json()["entries"][0]["symbol"] == "MSFT"
        refused = offline.post("/api/scans/runs", headers=ORIGIN, json=payload | {"run_id": str(uuid4())})
        assert refused.status_code == 409
