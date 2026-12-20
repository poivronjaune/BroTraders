import asyncio
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from brotools.api.app import create_app
from brotools.common.settings import ApiSettings
from brotools.data.csv_source import utc_minute
from brotools.data.historical import HistoricalStore
from brotools.data.replay import MINUTE, ReplayConflict, ReplayService, load_replay

DAY = date(2026, 11, 27)  # US early close, after the DST transition
ORIGIN = {"Origin": "http://localhost:8080"}


def fill_database(path):
    with HistoricalStore(path) as store, store.db:
        store.db.execute("INSERT INTO series VALUES (1, 'NYSE', 'ABC')")
        store.db.executemany("INSERT INTO bars VALUES (1, ?, '1,1,1,1,0', 20261128)", [
            (utc_minute(f"{DAY} {time}"),) for time in ("09:29", "09:30", "09:32", "12:59", "13:00")
        ])
        return load_replay(store.db, "NYSE", "ABC", DAY)


def test_clock_controls_gaps_end_and_shutdown_without_wall_sleep(tmp_path):
    snapshot = fill_database(tmp_path / "historical.db")

    async def verify():
        gates = asyncio.Queue()

        async def wait(delay):
            gate = asyncio.get_running_loop().create_future()
            gates.put_nowait((delay, gate))
            await gate

        replay = ReplayService(wait)
        opened = await replay.open(snapshot)
        session = opened["session_id"]
        assert opened["status"] == "paused"
        assert opened["bars"] == ()
        clock = replay.clock
        pending = asyncio.create_task(clock.sleep_until(snapshot.opens_at + MINUTE * 2))
        first = await replay.control(session, "step")
        assert len(first["bars"]) == 1
        assert first["last_minute_had_bar"]
        assert not pending.done()
        gap = await replay.control(session, "step")
        assert not gap["last_minute_had_bar"]
        assert gap["bars"] == first["bars"]
        await pending

        playing = await replay.control(session, "play")
        slow, abandoned = await gates.get()
        assert 59 <= slow <= 60
        with pytest.raises(ReplayConflict):
            await replay.control(session, "step")
        faster = await replay.control(session, "speed", 120)
        fast, tick = await gates.get()
        assert 0 < fast <= 0.5
        assert abandoned.cancelled()
        tick.set_result(None)
        _, advanced = await replay.updates(faster["sequence"])
        assert advanced["time"] == playing["time"] + MINUTE
        assert len(advanced["bars"]) == 2
        _, old_tick = await gates.get()
        paused = await replay.control(session, "pause")
        assert paused["time"] == advanced["time"]
        waiting_on_old = asyncio.create_task(clock.sleep_until(snapshot.closes_at))
        restarted = await replay.control(session, "restart")
        with pytest.raises(asyncio.CancelledError):
            await waiting_on_old
        assert old_tick.cancelled() or not old_tick.done()
        assert restarted["time"] == snapshot.opens_at and not restarted["bars"]
        assert restarted["speed"] == 120
        with pytest.raises(ReplayConflict):
            await replay.control(session, "step")

        session = restarted["session_id"]
        steps = int((snapshot.closes_at - snapshot.opens_at) / MINUTE)
        await asyncio.gather(*(replay.control(session, "step") for _ in range(steps)))
        finished = await replay.state()
        assert finished["time"] == snapshot.closes_at
        assert finished["status"] == "finished"
        assert finished["bars"] == snapshot.bars
        assert len(finished["bars"]) == 3
        with pytest.raises(ReplayConflict):
            await replay.control(session, "play")
        new = await replay.control(session, "restart")
        end_waiter = asyncio.create_task(replay.clock.sleep_until(new["time"] + timedelta(hours=1)))
        await replay.shutdown()
        with pytest.raises(asyncio.CancelledError):
            await end_waiter

    asyncio.run(verify())


def test_replay_http_stream_reconnect_and_pinned_data(tmp_path):
    path = tmp_path / "historical.db"
    fill_database(path)
    settings = tmp_path / "settings.yaml"
    settings.write_text(f"data:\n  historical: {tmp_path.as_posix()}\n", encoding="utf-8")
    app = create_app(ApiSettings(), settings, simulated=True)
    query = {"exchange": " nyse ", "ticker": "abc", "day": DAY.isoformat()}
    address = "/api/replay"
    stream = "ws://localhost:8000/api/replay/stream"
    with TestClient(app, base_url="http://localhost:8000") as client:
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(stream, headers={"Origin": "http://elsewhere.example"}):
                pytest.fail("an unconfigured origin connected")
        with client.websocket_connect(stream, headers=ORIGIN) as socket:
            assert socket.receive_json()["data"] is None
            assert client.get(address).status_code == 404
            assert client.post(address, json=query).status_code == 403
            for invalid in ({"ticker": "missing"}, {"day": "2026-11-26"}, {"exchange": "UNKNOWN"}):
                assert client.post(address, json=query | invalid, headers=ORIGIN).status_code == 422
            response = client.post(address, json=query, headers=ORIGIN)
            assert response.status_code == 201
            state = response.json()
            assert state["time"].startswith("2026-11-27T14:30")
            assert state["expected_minutes"] == 210
            assert state["available_bars"] == 3
            assert state["source"] == "Local historical data"
            assert not state["bars"]
            assert socket.receive_json()["data"] == state
            control = f"{address}/{state['session_id']}/control"
            assert client.post(control, json={"action": "speed"}, headers=ORIGIN).status_code == 422
            assert client.post(control, json={"action": "speed", "speed": 601}, headers=ORIGIN).status_code == 422
            first = client.post(control, json={"action": "step"}, headers=ORIGIN).json()
            assert len(first["bars"]) == 1
            assert socket.receive_json()["data"] == first
        with HistoricalStore(path) as store, store.db:
            store.db.execute("UPDATE bars SET ohlcv = '2,2,2,2,0'")
        with client.websocket_connect(stream, headers=ORIGIN) as socket:
            assert socket.receive_json()["data"] == client.get(address).json() == first
            restart = client.post(control, json={"action": "restart"}, headers=ORIGIN).json()
            assert restart["bars"] == []
            assert socket.receive_json()["data"] == restart
            assert client.post(control, json={"action": "step"}, headers=ORIGIN).status_code == 409
            control = f"{address}/{restart['session_id']}/control"
            again = client.post(control, json={"action": "step"}, headers=ORIGIN).json()
            assert again["bars"] == first["bars"]
            response = client.post(address, json=query, headers=ORIGIN).json()
            control = f"{address}/{response['session_id']}/control"
            assert client.post(control, json={"action": "step"}, headers=ORIGIN).json()["bars"][0]["open"] == "2"


def test_simulated_mode_does_not_mount_paper_routes_or_touch_the_portfolio(tmp_path, monkeypatch):
    portfolio = tmp_path / "portfolio.db"
    portfolio.write_bytes(b"paper portfolio and journal sentinel")
    modified = portfolio.stat().st_mtime_ns

    def no_paper_service(*args, **kwargs):
        pytest.fail("simulated startup must not initialize paper services")

    monkeypatch.setattr("brotools.api.app.PortfolioService", no_paper_service)
    monkeypatch.setattr("brotools.api.app.AccountRuntime", no_paper_service)
    app = create_app(
        ApiSettings(), tmp_path / "settings.yaml", simulated=True, portfolio_path=portfolio,
    )
    with TestClient(app, base_url="http://localhost:8000") as client:
        assert client.get("/api/status").json()["connection"]["account_type"] == "simulated"
        paths = client.get("/openapi.json").json()["paths"]
        assert "/api/replay" in paths
        for path in ("/api/account", "/api/journal/DU123", "/api/broker/connect",
                     "/api/budget/reset", "/api/trades/preview", "/api/trades/proposals",
                     "/api/trades/proposals/DU123/example/approve"):
            assert path not in paths
            assert client.request("POST", path, headers=ORIGIN).status_code == 404
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect("ws://localhost:8000/api/stream", headers=ORIGIN):
                pytest.fail("paper account stream is mounted in simulated mode")
    assert portfolio.read_bytes() == b"paper portfolio and journal sentinel"
    assert portfolio.stat().st_mtime_ns == modified
    assert list(tmp_path.glob("portfolio.db-*")) == []
