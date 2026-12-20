"""M0-T5: endpoints, validation errors, origin and host checks."""

import logging
import socket
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import httpx2
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

import brotools
from brotools.api import create_app
from brotools.api.__main__ import main
from brotools.calendar import Clock
from brotools.common import history, logs, settings as s

NOW = datetime(2026, 12, 7, 14, 30, tzinfo=UTC)
BASE = "http://127.0.0.1:8000"
WEB = "http://127.0.0.1:8080"
FROM_WEB = {"Origin": WEB}


class FixedClock(Clock):
    def now(self):
        return NOW

    async def sleep_until(self, moment):
        raise NotImplementedError


@pytest.fixture(autouse=True)
def closed_log():
    yield
    logs.close_logging()


@pytest.fixture
def file(tmp_path):
    return tmp_path / "settings.yaml"


@pytest.fixture
def folder(tmp_path):
    return tmp_path / "LOGS"


@pytest.fixture
def broker_port():
    with socket.socket() as bound:
        bound.bind(("127.0.0.1", 0))
        yield bound.getsockname()[1]


@pytest.fixture
def client(file, folder, broker_port, tmp_path):
    file.write_text(f"connection:\n  tws_port: {broker_port}\n", encoding="utf-8")
    app = create_app(s.ApiSettings(), file, folder, FixedClock(),
                     portfolio_path=tmp_path / "portfolio.db")
    with TestClient(app, base_url=BASE) as test_client:
        test_client.post("/api/broker/disconnect", headers=FROM_WEB).raise_for_status()
        file.unlink()
        yield test_client


def patch(client, body):
    return client.patch("/api/settings", json=body, headers=FROM_WEB)


def test_status(client):
    response = client.get("/api/status")
    assert response.status_code == 200
    assert response.json() == {
        "name": "BroTraders",
        "version": brotools.__version__,
        "time": "2026-12-07T14:30:00Z",
        "started_at": "2026-12-07T14:30:00Z",
        "account_mode": "paper",
        "broker": "not_connected",
        "connection": {
            "state": "disconnected", "account_type": "unknown",
            "account_id": None, "message": None,
        },
        "settings_ok": True,
        "problems": [],
        "warnings": [],
    }


def test_status_reports_an_invalid_file(client, file):
    file.write_text("account:\n  mode: live\n", encoding="utf-8")
    body = client.get("/api/status").json()
    assert body["settings_ok"] is False
    assert body["account_mode"] is None
    assert body["problems"][0].startswith("account.mode: ")


def test_instrument_lookup_requires_connection_and_valid_symbol(client):
    response = client.get("/api/instruments", params={"symbol": "AAPL"})
    assert response.status_code == 503
    assert "Not connected" in response.json()["error"]
    response = client.get("/api/instruments", params={"symbol": "*"})
    assert response.status_code == 422


def test_regular_session_is_available_without_ibkr(client):
    response = client.get("/api/sessions/us")
    assert response.status_code == 200
    assert response.json() == {
        "trading_date": "2026-12-07",
        "as_of": "2026-12-07T14:30:00Z",
        "opens_at": "2026-12-07T14:30:00Z",
        "closes_at": "2026-12-07T21:00:00Z",
        "block_reason": None,
    }


PREVIEW = {
    "symbol": "SHOP", "broker_id": "195014116",
    "entry_price": "50.00", "stop_price": "49.00", "target_price": "52.00",
}


def test_disconnected_trade_preview_has_no_executable_terms(client):
    response = client.post("/api/trades/preview", headers=FROM_WEB, json=PREVIEW)
    assert response.status_code == 200
    result = response.json()
    assert "Not connected to an IBKR paper account" in result["block_reasons"]
    assert result["terms"] is result["maximum_quantity"] is None


@pytest.mark.parametrize("invalid", [
    {"quantity": "12"}, {"quantity": 1.5}, {"quantity": 0}, {"quantity": True},
    {"side": "sell"}, {"entry_price": "NaN"}, {"stop_price": "-4"},
    {"broker_id": "SHOP"}, {"outside_regular_hours": True},
])
def test_trade_preview_validates_api_payload(client, invalid):
    response = client.post("/api/trades/preview", headers=FROM_WEB, json=PREVIEW | invalid)
    assert response.status_code == 422


def test_trade_preview_refuses_unconfigured_origin(client):
    response = client.post("/api/trades/preview", headers={"Origin": "http://example.test"}, json=PREVIEW)
    assert response.status_code == 403


def test_proposal_cannot_be_saved_from_disconnected_preview(client):
    response = client.post("/api/trades/proposals", headers=FROM_WEB, json=PREVIEW)
    assert response.status_code == 409
    assert "Not connected" in response.json()["error"]
    assert client.get("/api/journal/DU1").json()["proposals"] == []


def test_journal_validates_paper_accounts_notes_and_origins(client):
    proposal_id = "a" * 32
    route = f"/api/journal/DU1/{proposal_id}"
    assert client.get(route).status_code == 404
    assert client.get("/api/journal/U1").status_code == 422
    assert client.post(f"{route}/notes", json={"text": "example"}).status_code == 403
    assert client.post(f"{route}/notes", headers=FROM_WEB, json={"text": " \n "}).status_code == 422
    assert client.post(f"{route}/notes", headers=FROM_WEB, json={"text": "example"}).status_code == 404


def test_approval_requires_allowed_origin_and_an_existing_proposal(client):
    route = f"/api/trades/proposals/DU1/{'a' * 32}/approve"
    assert client.post(route).status_code == 403
    assert client.post(route, headers=FROM_WEB).status_code == 404
    response = patch(client, {"account": {"paper_order_verification": True}})
    assert response.status_code == 403
    assert "account.paper_order_verification" in response.json()["problems"]


def test_read_settings(client, file):
    body = client.get("/api/settings").json()
    assert body["settings"] == s.Settings().model_dump()
    assert body["warnings"] == []
    assert "canada.block_api_orders" in body["read_only"]
    assert not file.exists()  # reading writes nothing


def test_reading_shows_hand_edits_and_warnings(client, file):
    file.write_text("risk:\n  risk_per_trade_pct: 3\n", encoding="utf-8")
    body = client.get("/api/settings").json()
    assert body["settings"]["risk"]["risk_per_trade_pct"] == 3
    assert [w["setting"] for w in body["warnings"]] == ["risk.risk_per_trade_pct"]


def test_update_changes_only_what_is_given(client, file, folder):
    file.write_text("risk:\n  max_open_positions: 2\n", encoding="utf-8")
    response = patch(client, {
        "risk": {"risk_per_trade_pct": 2.5},
        "commissions": {"us": {"fixed": {"per_share_usd": 0.01}}},
    })
    assert response.status_code == 200
    body = response.json()
    assert body["changed"] == [
        {"setting": "risk.risk_per_trade_pct", "old": 1.0, "new": 2.5},
        {"setting": "commissions.us.fixed.per_share_usd", "old": 0.005, "new": 0.01},
    ]
    assert "above the warning limit" in body["warnings"][0]["message"]

    saved = s.load_settings(file)
    assert saved.risk.risk_per_trade_pct == 2.5
    assert saved.risk.max_open_positions == 2
    assert saved.commissions.us.fixed.min_per_order_usd == 1.00
    recorded = history.read_history(folder)[-2:]
    assert {c.source for c in recorded} == {"platform"}
    assert {c.time for c in recorded} == {"2026-12-07T14:30:00+00:00"}


def test_update_survives_a_restart(client, file, folder, broker_port):
    patch(client, {"account": {"virtual_budget_usd": 8000}})
    saved = s.load_settings(file)
    s.save_settings(saved.model_copy(update={
        "connection": s.ConnectionSettings(tws_port=broker_port),
    }), file)
    again = create_app(s.ApiSettings(), file, folder)
    with TestClient(again, base_url=BASE) as other:
        settings = other.get("/api/settings").json()["settings"]
    assert settings["account"]["virtual_budget_usd"] == 8000


def test_update_is_logged(client, folder):
    logs.setup_logging(folder)
    patch(client, {"risk": {"risk_per_trade_pct": 3}})
    text = (folder / logs.LOG_NAME).read_text(encoding="utf-8")
    assert "risk.risk_per_trade_pct from 1.0 to 3.0" in text
    assert "above the warning limit of 2%" in text


def test_log_level_applies_at_once(client, folder):
    logs.setup_logging(folder)
    patch(client, {"log": {"level": "warning"}})
    assert logging.getLogger("brotools").level == logging.WARNING


@pytest.mark.parametrize(
    "body", [{}, {"risk": {}}, {"risk": {"risk_per_trade_pct": 1}}]
)
def test_no_change_writes_nothing(client, file, folder, body):
    response = patch(client, body)
    assert response.status_code == 200
    assert response.json()["changed"] == []
    assert not file.exists()
    assert not folder.exists()


@pytest.mark.parametrize(
    "body, expected",
    [
        ({"risk": {"risk_per_trade_pct": -1}}, "risk.risk_per_trade_pct: "),
        ({"risk": {"risk_per_trade_pct": "2"}}, "risk.risk_per_trade_pct: "),
        ({"risk": {"max_open_positions": None}}, "risk.max_open_positions: "),
        ({"risk": {"typo": 1}}, "risk.typo: unknown setting"),
        ({"risk": 5}, "risk: "),
        ({"riks": {}}, "riks: unknown setting"),
        ({"account": {"mode": "live"}}, "account.mode: "),
        ({"connection": {"tws_port": 7496}}, "connection.tws_port: "),
    ],
)
def test_invalid_values_are_refused(client, file, body, expected):
    response = patch(client, body)
    assert response.status_code == 422
    assert response.json()["error"] == "Invalid settings"
    assert response.json()["problems"][0].startswith(expected)
    assert not file.exists()


def test_one_invalid_value_refuses_the_whole_change(client, file):
    body = {"risk": {"risk_per_trade_pct": 0.5, "max_open_positions": 0}}
    assert patch(client, body).status_code == 422
    assert not file.exists()


@pytest.mark.parametrize(
    "content",
    [
        b"not json",
        b"[1, 2]",
        b'"text"',
        b"null",
        b"",
        b'{"risk": {"risk_per_trade_pct": NaN}}',
        b'{"account": {"virtual_budget_usd": Infinity}}',
        b'{"account": {"virtual_budget_usd": 1' + b"0" * 400 + b"}}",
        b'{"data": {"folder": "\\ud800"}}',
    ],
)
def test_unusable_bodies_are_refused(client, file, content):
    headers = FROM_WEB | {"Content-Type": "application/json"}
    response = client.patch("/api/settings", content=content, headers=headers)
    assert response.status_code in (400, 422)
    assert set(response.json()) == {"error", "problems"}
    assert not file.exists()


def test_body_must_be_declared_as_json(client, file):
    headers = FROM_WEB | {"Content-Type": "text/plain"}
    content = b'{"risk": {"risk_per_trade_pct": 2}}'
    response = client.patch("/api/settings", content=content, headers=headers)
    assert response.status_code == 422
    assert not file.exists()


@pytest.mark.parametrize(
    "body, name",
    [
        ({"canada": {"block_api_orders": False}}, "canada.block_api_orders"),
        ({"api": {"port": 9000}}, "api.port"),
        ({"api": {"web_origins": ["http://localhost:9999"]}}, "api.web_origins"),
    ],
)
def test_file_only_settings_cannot_be_changed(client, file, body, name):
    body = body | {"risk": {"risk_per_trade_pct": 0.5}}
    response = patch(client, body)
    assert response.status_code == 403
    assert response.json()["problems"] == [name]
    assert not file.exists()  # nothing else from the request was saved


def test_sending_unchanged_file_only_settings_is_accepted(client):
    everything = client.get("/api/settings").json()["settings"]
    everything["risk"]["risk_per_trade_pct"] = 0.5
    response = patch(client, everything)
    assert response.status_code == 200
    assert [c["setting"] for c in response.json()["changed"]] == [
        "risk.risk_per_trade_pct"
    ]


def test_override_set_in_the_file_is_kept(client, file):
    file.write_text("canada:\n  block_api_orders: false\n", encoding="utf-8")
    assert patch(client, {"risk": {"risk_per_trade_pct": 0.5}}).status_code == 200
    assert s.load_settings(file).canada.block_api_orders is False


def test_an_invalid_file_is_not_overwritten(client, file):
    file.write_text("account:\n  mode: live\n", encoding="utf-8")
    before = file.read_bytes()
    assert client.get("/api/settings").status_code == 409
    response = patch(client, {"account": {"mode": "paper"}})
    assert response.status_code == 409
    assert response.json()["problems"][0].startswith("account.mode: ")
    assert file.read_bytes() == before


def test_a_failed_save_is_reported(client, monkeypatch):
    def fail(*args, **kwargs):
        raise PermissionError("file is locked")

    monkeypatch.setattr("brotools.api.app.save_and_record", fail)
    response = patch(client, {"risk": {"risk_per_trade_pct": 0.5}})
    assert response.status_code == 500
    assert response.json()["problems"] == ["file is locked"]


def test_changes_at_the_same_time_are_all_kept(client, file):
    bodies = [
        {"risk": {"risk_per_trade_pct": 0.5}},
        {"risk": {"max_open_positions": 2}},
        {"risk": {"max_position_pct": 25}},
        {"account": {"virtual_budget_usd": 9000}},
    ]
    with ThreadPoolExecutor(len(bodies)) as pool:
        codes = [r.status_code for r in pool.map(lambda b: patch(client, b), bodies)]
    assert codes == [200] * len(bodies)
    saved = s.load_settings(file)
    assert saved.risk.risk_per_trade_pct == 0.5
    assert saved.risk.max_open_positions == 2
    assert saved.risk.max_position_pct == 25
    assert saved.account.virtual_budget_usd == 9000


@pytest.mark.parametrize(
    "origin",
    [
        None,
        "null",
        "https://evil.example",
        "http://127.0.0.1:8081",
        "https://127.0.0.1:8080",
        "http://127.0.0.1:8080.evil.example",
        "http://127.0.0.1:8000",  # the backend itself
    ],
)
@pytest.mark.parametrize("method", ["PATCH", "PUT", "POST", "DELETE"])
def test_changes_from_elsewhere_are_refused(client, file, method, origin):
    headers = {} if origin is None else {"Origin": origin}
    response = client.request(
        method,
        "/api/settings",
        json={"risk": {"risk_per_trade_pct": 2}},
        headers=headers,
    )
    assert response.status_code == 403
    assert "access-control-allow-origin" not in response.headers
    assert not file.exists()


def test_two_origin_headers_are_refused(client, file):
    response = client.patch(
        "/api/settings",
        json={"risk": {"risk_per_trade_pct": 2}},
        headers=[("Origin", WEB), ("Origin", "https://evil.example")],
    )
    assert response.status_code == 403
    assert not file.exists()


@pytest.mark.parametrize("origin", s.ApiSettings().web_origins)
def test_the_web_client_may_read_and_change(client, origin):
    headers = {"Origin": origin}
    read = client.get("/api/settings", headers=headers)
    assert read.headers["access-control-allow-origin"] == origin
    preflight = client.options(
        "/api/settings",
        headers=headers | {"Access-Control-Request-Method": "PATCH",
                           "Access-Control-Request-Headers": "content-type"},
    )
    assert preflight.status_code == 200
    assert "PATCH" in preflight.headers["access-control-allow-methods"]
    change = client.patch("/api/settings", json={}, headers=headers)
    assert change.status_code == 200
    assert change.headers["access-control-allow-origin"] == origin


def test_other_pages_cannot_read_the_answers(client):
    headers = {"Origin": "https://evil.example"}
    read = client.get("/api/settings", headers=headers)
    assert "access-control-allow-origin" not in read.headers
    preflight = client.options(
        "/api/settings",
        headers=headers | {"Access-Control-Request-Method": "PATCH"},
    )
    assert preflight.status_code == 400
    assert "access-control-allow-origin" not in preflight.headers


@pytest.mark.parametrize(
    "host",
    [
        "evil.example",
        "evil.example:8000",
        "127.0.0.1",
        "127.0.0.1:9000",
        "127.0.0.1:8000.evil.example",
        "192.168.1.10:8000",
    ],
)
@pytest.mark.parametrize("method", ["GET", "PATCH"])
def test_foreign_hosts_are_refused(client, file, method, host):
    response = client.request(
        method, "/api/settings", headers=FROM_WEB | {"Host": host}
    )
    assert response.status_code == 400
    assert not file.exists()


def test_localhost_is_accepted(client):
    response = client.get("/api/status", headers={"Host": "localhost:8000"})
    assert response.status_code == 200


@pytest.mark.parametrize("origin", [{}, {"Origin": "https://evil.example"}])
def test_websockets_from_elsewhere_are_refused(client, origin):
    headers = {"Host": "127.0.0.1:8000"} | origin
    with pytest.raises(WebSocketDisconnect) as closed:
        with client.websocket_connect("/api/stream", headers=headers):
            pass
    assert closed.value.code == 1008


def test_websocket_rejects_a_foreign_host_even_with_an_allowed_origin(client):
    headers = FROM_WEB | {"Host": "other.example:8000"}
    with pytest.raises(WebSocketDisconnect) as closed:
        with client.websocket_connect("/api/stream", headers=headers):
            pass
    assert closed.value.code == 1008


def test_configured_origin_replaces_the_default(file, folder, broker_port):
    api = s.ApiSettings(port=9100, web_origins=["http://localhost:3000"])
    file.write_text(f"connection:\n  tws_port: {broker_port}\n", encoding="utf-8")
    app = create_app(api, file, folder)
    with TestClient(app, base_url="http://127.0.0.1:9100") as client:
        allowed = client.patch(
            "/api/settings", json={}, headers={"Origin": "http://localhost:3000"}
        )
        assert allowed.status_code == 200
        refused = client.patch("/api/settings", json={}, headers=FROM_WEB)
        assert refused.status_code == 403


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/nothing"])
def test_unknown_pages(client, path):
    response = client.get(path)
    assert response.status_code == 404
    assert response.json() == {"error": "Not Found", "problems": []}


def test_the_api_is_described(client):
    paths = client.get("/openapi.json").json()["paths"]
    assert set(paths) == {
        "/api/status", "/api/settings", "/api/account", "/api/broker/connect",
        "/api/broker/disconnect", "/api/budget/reset", "/api/budget/adjustment",
        "/api/instruments", "/api/sessions/us", "/api/trades/preview",
        "/api/historical/catalog", "/api/historical/quality",
        "/api/scans/watchlist", "/api/scans/profiles", "/api/scans/profiles/{profile_id}",
        "/api/scans/runs", "/api/scans/runs/{run_id}",
        "/api/trades/proposals", "/api/journal/{account_id}",
        "/api/trades/proposals/{account_id}/{proposal_id}/approve",
        "/api/journal/{account_id}/{proposal_id}", "/api/journal/{account_id}/{proposal_id}/notes",
    }
    assert set(paths["/api/instruments"]) == set(paths["/api/sessions/us"]) == {"get"}


def test_account_and_live_budget_while_disconnected(client):
    assert patch(client, {"account": {"virtual_budget_usd": 6000}}).is_success
    with client.websocket_connect("/api/stream", headers=FROM_WEB | {"Host": "127.0.0.1:8000"}) as stream:
        first = stream.receive_json()
        assert first["type"] == "snapshot"
        assert first["data"]["stale"]
        assert first["data"]["account"] is None
        assert first["data"]["connection"]["state"] == "disconnected"
        assert first["data"]["budget"]["budget_usd"] == "6000.0"

        reset = client.post("/api/budget/reset", headers=FROM_WEB, json={"note": "start"})
        assert reset.status_code == 200
        stream.receive_json()
        adjustment = client.post("/api/budget/adjustment", headers=FROM_WEB,
                                 json={"amount_usd": "-25.50", "note": "missed fill"})
        assert adjustment.status_code == 200
        latest = stream.receive_json()["data"]
        assert latest["budget"]["budget_usd"] == "5974.50"
        assert latest == adjustment.json() == client.get("/api/account").json()


@pytest.mark.parametrize("amount", [None, "0", "NaN", "Infinity", True, "1e100", "oops"])
def test_invalid_adjustments_do_not_change_the_budget(client, amount):
    response = client.post("/api/budget/adjustment", headers=FROM_WEB,
                           json={"amount_usd": amount})
    assert response.status_code == 422
    assert response.json()["problems"]
    assert client.get("/api/account").json()["budget"]["budget_usd"] == "5000.0"


@pytest.mark.parametrize("path", [
    "/api/broker/connect", "/api/broker/disconnect", "/api/budget/reset",
    "/api/budget/adjustment",
])
def test_account_commands_require_the_configured_origin(client, path):
    assert client.post(path).status_code == 403
    response = client.post(path, headers={"Origin": "https://foreign.example"})
    assert response.status_code == 403
    assert "access-control-allow-origin" not in response.headers


def test_account_post_preflight(client):
    response = client.options("/api/budget/adjustment", headers=FROM_WEB | {
        "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "content-type",
    })
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == WEB


def test_connect_resumes_then_disconnect_stops(client):
    response = client.post("/api/broker/connect", headers=FROM_WEB)
    assert response.status_code == 200
    assert response.json()["state"] == "connecting"
    stopped = client.post("/api/broker/disconnect", headers=FROM_WEB)
    assert stopped.json()["state"] == "disconnected"
    assert client.get("/api/status").json()["connection"] == stopped.json()


@pytest.mark.parametrize(
    "origin",
    [
        "*",
        "null",
        "https://example.com",
        "http://192.168.1.10:8080",
        "http://127.0.0.1:8080/",
        "http://127.0.0.1:80",
        "http://127.0.0.1:70000",
        "127.0.0.1:8080",
    ],
)
def test_only_origins_of_this_computer_can_be_configured(origin):
    with pytest.raises(s.SettingsError, match="api.web_origins"):
        s.parse_settings({"api": {"web_origins": [origin]}})


def test_invalid_settings_stop_the_start(file, folder):
    file.write_text("account:\n  mode: live\n", encoding="utf-8")
    assert main(["--file", str(file), "--logs", str(folder)]) == 1


def test_the_backend_runs_on_its_own(file, folder, broker_port):
    """Start it as a user does, with no web client, and call it over the network."""
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    file.write_text(f"api:\n  port: {port}\nconnection:\n  tws_port: {broker_port}\n",
                    encoding="utf-8")
    process = subprocess.Popen(
        [sys.executable, "-m", "brotools.api",
         "--file", str(file), "--logs", str(folder)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    url = f"http://127.0.0.1:{port}/api"
    try:
        with httpx2.Client(trust_env=False, timeout=5) as client:
            deadline = time.monotonic() + 20
            while True:
                try:
                    status = client.get(f"{url}/status")
                    break
                except httpx2.TransportError:
                    assert process.poll() is None, "the backend stopped"
                    assert time.monotonic() < deadline, "the backend did not answer"
                    time.sleep(0.1)
            assert status.json()["version"] == brotools.__version__
            assert "server" not in status.headers
            assert status.json()["connection"]["state"] in ("connecting", "disconnected")

            change = {"risk": {"risk_per_trade_pct": 0.5}}
            refused = client.patch(f"{url}/settings", json=change)
            assert refused.status_code == 403
            accepted = client.patch(f"{url}/settings", json=change, headers=FROM_WEB)
            assert accepted.status_code == 200
    finally:
        process.terminate()
        process.wait(timeout=10)
    assert s.load_settings(file).risk.risk_per_trade_pct == 0.5
