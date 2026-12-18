"""M0-T6: the requests the page sends are accepted, and survive a restart."""

import json
import shutil
import socket
import subprocess
from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from brotools.api import create_app
from brotools.common import logs, settings as s

BASE = "http://127.0.0.1:8000"
WEB = Path(__file__).resolve().parents[2] / "web"


@pytest.fixture(autouse=True)
def closed_log():
    yield
    logs.close_logging()


@contextmanager
def app_client(file, folder):
    with socket.socket() as bound:
        bound.bind(("127.0.0.1", 0))
        port = bound.getsockname()[1]
        settings = s.load_settings(file).model_copy(update={
            "connection": s.ConnectionSettings(tws_port=port),
        })
        s.save_settings(settings, file)
        app = create_app(s.ApiSettings(), file, folder, portfolio_path=file.with_suffix(".db"))
        with TestClient(app, base_url=BASE) as client:
            yield client


@pytest.mark.parametrize("origin", ["http://127.0.0.1:8080", "http://localhost:8080"])
def test_the_page_can_save_from_either_address(tmp_path, origin):
    file, folder = tmp_path / "settings.yaml", tmp_path / "LOGS"
    with app_client(file, folder) as client:
        # The browser asks first, then sends the change.
        preflight = client.options(
            "/api/settings",
            headers={"Origin": origin, "Access-Control-Request-Method": "PATCH",
                     "Access-Control-Request-Headers": "content-type"},
        )
        assert preflight.status_code == 200
        assert preflight.headers["access-control-allow-origin"] == origin
        reply = client.patch(
            "/api/settings",
            content=json.dumps({"risk": {"risk_per_trade_pct": 0.5}}),
            headers={"Origin": origin, "Content-Type": "application/json"},
        )
        assert reply.status_code == 200
        assert reply.headers["access-control-allow-origin"] == origin


def test_whole_numbers_are_accepted_for_decimal_settings(tmp_path):
    # JavaScript writes 5000 and 1, never 5000.0 and 1.0.
    file, folder = tmp_path / "settings.yaml", tmp_path / "LOGS"
    body = {"account": {"virtual_budget_usd": 7500}, "risk": {"max_position_pct": 35},
            "commissions": {"us": {"fixed": {"min_per_order_usd": 2}}}}
    with app_client(file, folder) as client:
        reply = client.patch("/api/settings", json=body, headers={"Origin": "http://127.0.0.1:8080"})
    assert reply.status_code == 200, reply.text
    assert s.load_settings(file).account.virtual_budget_usd == 7500


def test_a_change_from_the_page_is_saved_logged_and_kept_after_a_restart(tmp_path):
    file, folder = tmp_path / "settings.yaml", tmp_path / "LOGS"
    web = {"Origin": "http://127.0.0.1:8080"}
    with app_client(file, folder) as client:
        reply = client.patch("/api/settings", json={"risk": {"risk_per_trade_pct": 1.5}}, headers=web)
        assert reply.json()["changed"][0]["setting"] == "risk.risk_per_trade_pct"
    logs.close_logging()

    history = [json.loads(line) for line in (folder / "settings_history.jsonl").read_text().splitlines()]
    assert any(e["setting"] == "risk.risk_per_trade_pct" and e["new"] == 1.5 for e in history)

    with app_client(file, folder) as restarted:  # a new backend process, same files
        view = restarted.get("/api/settings").json()
    assert view["settings"]["risk"]["risk_per_trade_pct"] == 1.5


def test_the_page_can_show_the_override_but_not_change_it(tmp_path):
    file, folder = tmp_path / "settings.yaml", tmp_path / "LOGS"
    with app_client(file, folder) as client:
        view = client.get("/api/settings").json()
        assert "canada.block_api_orders" in view["read_only"]
        refused = client.patch("/api/settings", json={"canada": {"block_api_orders": False}},
                               headers={"Origin": "http://127.0.0.1:8080"})
    assert refused.status_code == 403
    assert s.load_settings(file).canada.block_api_orders is True


def test_the_account_page_sends_accepted_requests(tmp_path):
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is needed to execute the browser API wrapper")
    script = """
global.window = {};
global.location = { protocol: "http:", hostname: "127.0.0.1" };
const calls = [];
global.fetch = async (url, options) => {
  calls.push({ url, ...options });
  return { ok: true, json: async () => ({}) };
};
global.WebSocket = class { constructor(url) { calls.push({ stream: String(url) }); } };
require(process.argv[1]);
(async () => {
  await window.BroApi.account();
  await window.BroApi.disconnect();
  await window.BroApi.resetBudget("New period");
  await window.BroApi.adjustBudget("-12.50", "Missed fill");
  window.BroApi.accountStream();
  await window.BroApi.connect();
  console.log(JSON.stringify(calls));
})();
"""
    result = subprocess.run([node, "-e", script, str(WEB / "js" / "api.js")],
                            capture_output=True, text=True, timeout=10, check=True)
    calls = json.loads(result.stdout)
    origin = {"Origin": "http://127.0.0.1:8080"}
    snapshots = []
    with app_client(tmp_path / "settings.yaml", tmp_path / "LOGS") as client:
        for call in calls:
            if "stream" in call:
                assert call["stream"] == "ws://127.0.0.1:8000/api/stream"
                with client.websocket_connect(call["stream"], headers=origin) as stream:
                    assert stream.receive_json()["data"]["budget"]["budget_usd"] == "4987.50"
                continue
            response = client.request(call["method"], call["url"], content=call.get("body"),
                                      headers=origin | call.get("headers", {}))
            response.raise_for_status()
            if "budget" in response.json():
                snapshots.append(response.json())
    assert snapshots[1]["budget"]["starting_usd"] == "5000.0"
    assert snapshots[2]["budget"]["adjustments_usd"] == "-12.50"
