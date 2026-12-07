"""M0-T6: the requests the page sends are accepted, and survive a restart."""

import json

import pytest
from fastapi.testclient import TestClient

from brotools.api import create_app
from brotools.common import logs, settings as s

BASE = "http://127.0.0.1:8000"


@pytest.fixture(autouse=True)
def closed_log():
    yield
    logs.close_logging()


def app_client(file, folder):
    return TestClient(create_app(s.ApiSettings(), file, folder), base_url=BASE)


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
