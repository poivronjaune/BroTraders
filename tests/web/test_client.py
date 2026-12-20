"""M0-T6: the web client files, and that the page matches the backend."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from brotools.api.app import READ_ONLY
from brotools.common.settings import Settings

WEB = Path(__file__).resolve().parents[2] / "web"
FILES = [
    "index.html", "setup.html", "trade.html", "journal.html", "config.js", "css/style.css",
    "js/api.js", "js/account.js", "js/setup.js", "js/fields.json", "js/paper.js", "js/trade.js", "js/journal.js",
    "quality.html", "replay.html", "js/quality.js", "js/replay.js",
    "scans.html", "js/scans.js",
]


def text(name):
    return (WEB / name).read_text(encoding="utf-8")


def leaves(values, prefix=""):
    for name, value in values.items():
        if isinstance(value, dict):
            yield from leaves(value, f"{prefix}{name}.")
        else:
            yield f"{prefix}{name}"


@pytest.fixture(scope="module")
def catalogue():
    return json.loads(text("js/fields.json"))


@pytest.fixture(scope="module")
def fields(catalogue):
    return [field for section in catalogue["sections"] for field in section["fields"]]


def test_every_setting_is_described_once(fields):
    described = [field["path"] for field in fields]
    assert sorted(described) == sorted(leaves(Settings().model_dump()))


def test_settings_only_the_file_can_change_are_not_editable(fields):
    by_path = {field["path"]: field for field in fields}
    for path in READ_ONLY:
        assert by_path[path].get("editable") is False, path


def test_account_mode_cannot_be_edited(fields):
    assert {f["path"]: f for f in fields}["account.mode"]["editable"] is False


def test_fields_are_well_formed(fields):
    for field in fields:
        assert field["label"] and field["kind"] in {"number", "integer", "text", "choice", "bool", "list"}
        if field["kind"] == "choice":
            assert field["choices"]


def test_choices_are_the_values_the_backend_accepts(fields):
    by_path = {field["path"]: field for field in fields}
    expected = {
        "connection.application": {"tws", "gateway"},
        "commissions.plan": {"fixed", "tiered"},
        "log.level": {"debug", "info", "warning"},
        "account.mode": {"paper"},
    }
    for path, values in expected.items():
        assert {c["value"] for c in by_path[path]["choices"]} == values, path


def test_kinds_match_the_types_of_the_settings(fields):
    defaults = Settings().model_dump()
    for field in fields:
        value = defaults
        for name in field["path"].split("."):
            value = value[name]
        expected = {
            "integer": int, "number": (int, float), "text": str,
            "choice": str, "bool": bool, "list": list,
        }[field["kind"]]
        assert isinstance(value, expected), field["path"]
        if field["kind"] == "number":
            assert not isinstance(value, bool)


@pytest.mark.parametrize("name", FILES)
def test_files_exist(name):
    assert (WEB / name).is_file()


def test_the_page_is_titled_bro_traders():
    html = text("index.html")
    assert "<title>Bro Traders</title>" in html
    assert "<h1>Bro Traders</h1>" in html


def test_navigation_keeps_account_and_setup_separate():
    account = text("index.html")
    setup = text("setup.html")
    assert 'href="setup.html">Setup' in account
    assert 'href="./">Account' in setup
    assert 'src="js/account.js"' in account
    assert 'src="js/setup.js"' in setup
    assert 'id="settings-form"' not in account


def test_connection_notice_follows_live_status_and_stays_dismissed():
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is needed to execute the account page script")
    script = """
const assert = require("node:assert/strict");
const elements = new Map();
const element = (id) => {
  if (!elements.has(id)) {
    elements.set(id, { textContent: "", hidden: false, classList: { toggle() {} },
      replaceChildren() {}, removeAttribute() {}, append() {},
      addEventListener(_, callback) { this.click = callback; } });
  }
  return elements.get(id);
};
const socket = {};
const snapshot = (state) => ({
  connection: { state }, stale: state !== "connected",
  risk: { positions: [] }, budget: { commissions: {} }, warnings: [], positions: [], orders: [],
});
const send = (state) => socket.onmessage({
  data: JSON.stringify({ type: "snapshot", data: snapshot(state) }),
});
global.window = { BroApi: {
  accountStream: () => socket, status: async () => ({ version: "test" }),
  account: async () => snapshot("disconnected"),
  connect: async () => { send("connecting"); return {}; },
  disconnect: async () => { send("disconnected"); return {}; },
} };
global.document = { getElementById: element, createElement: () => element(Symbol()) };
global.location = { protocol: "http:" };
global.setTimeout = global.setInterval = () => 0;
require(process.argv[1]);
(async () => {
  send("disconnected");
  await element("connect").click();
  assert.equal(element("action-message-text").textContent, "Connection requested.");
  send("connected");
  assert.equal(element("chip-broker").textContent, "IBKR: connected");
  assert.equal(element("action-message-text").textContent, "Connected to IBKR.");
  element("close-action-message").click();
  assert.equal(element("action-message").hidden, true);
  await element("disconnect").click();
  await element("connect").click();
  element("close-action-message").click();
  send("connected");
  assert.equal(element("action-message").hidden, true);
})();
"""
    result = subprocess.run([node, "-e", script, str(WEB / "js" / "account.js")],
                            capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr


def test_page_loads_nothing_from_the_internet():
    # It must work offline, and must not leak anything to other sites.
    for name in FILES:
        addresses = re.findall(r"(?:https?:)?//[^\s\"')]+", text(name))
        # api.js builds the backend address from this page's own host name.
        addresses = [a for a in addresses if not a.startswith("//${location.hostname}")]
        outside = [a for a in addresses if not re.match(r"https?://(127\.0\.0\.1|localhost)\b", a)]
        assert not outside, f"{name}: {outside}"


def test_page_never_builds_html_from_values():
    for name in (file for file in FILES if file.endswith(".js")):
        source = text(name)
        for unsafe in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
            assert unsafe not in source, f"{name} uses {unsafe}"


def test_page_uses_only_endpoints_the_backend_has():
    used = set(re.findall(r'"(/api/[\w/]+)"', text("js/api.js")))
    assert used == {
        "/api/status", "/api/settings", "/api/account", "/api/stream",
        "/api/broker/connect", "/api/broker/disconnect", "/api/budget/reset",
        "/api/budget/adjustment", "/api/instruments", "/api/sessions/us", "/api/trades/preview",
        "/api/trades/proposals", "/api/journal", "/api/historical/catalog", "/api/historical/quality",
        "/api/replay", "/api/replay/stream",
        "/api/scans/watchlist", "/api/scans/profiles", "/api/scans/runs",
    }


def test_page_reads_the_fields_the_api_returns():
    source = text("js/setup.js")
    for name in ("read_only", "warnings", "settings_ok", "started_at", "account_mode", "broker", "version", "changed"):
        assert name in source, name


def test_paper_trade_browser_flow_and_api_requests():
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is needed to execute the paper trading scripts")
    script = Path(__file__).with_name("paper_flow.cjs")
    result = subprocess.run(
        [node, str(script), str(WEB)], capture_output=True, text=True, timeout=10,
    )
    assert result.returncode == 0, result.stderr
