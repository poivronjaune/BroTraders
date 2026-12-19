"""M0-T2: settings defaults, validation, warnings, saving and reloading."""

from pathlib import Path

import pytest

from brotools.common import settings as s


def write(tmp_path: Path, text: str, encoding: str = "utf-8") -> Path:
    path = tmp_path / "settings.yaml"
    path.write_text(text, encoding=encoding)
    return path


def test_defaults_without_a_file(tmp_path):
    loaded = s.load_settings(tmp_path / "absent.yaml")
    assert loaded.account.mode == "paper"
    assert loaded.account.virtual_budget_usd == 5000
    assert loaded.connection.application == "tws"
    assert loaded.connection.host == "127.0.0.1"
    assert loaded.connection.port == 7497
    assert loaded.risk.risk_per_trade_pct == 1
    assert loaded.risk.daily_loss_limit_pct == 3
    assert loaded.risk.max_open_positions == 3
    assert loaded.risk.max_position_pct == 40
    assert loaded.commissions.plan == "fixed"
    assert loaded.commissions.cost_warning_pct_of_risk == 10
    assert loaded.commissions.us.fixed.per_share_usd == 0.005
    assert loaded.commissions.us.fixed.min_per_order_usd == 1.00
    assert loaded.commissions.us.tiered.per_share_usd == 0.0035
    assert loaded.commissions.us.tiered.min_per_order_usd == 0.35
    assert loaded.canada.block_api_orders is True
    assert loaded.data.path == s.PROJECT_ROOT / "DATA"
    assert loaded.data.historical_path == s.PROJECT_ROOT / "HISTDATA"
    assert s.check_warnings(loaded) == []


def test_example_file_matches_the_defaults():
    assert s.EXAMPLE_PATH.exists()
    assert s.load_settings(s.EXAMPLE_PATH) == s.Settings()


@pytest.mark.parametrize("text", ["", "# only a comment\n"])
def test_empty_file_gives_defaults(tmp_path, text):
    assert s.load_settings(write(tmp_path, text)) == s.Settings()


def test_partial_file_keeps_other_defaults(tmp_path):
    text = "risk:\n  risk_per_trade_pct: 0.5\ncommissions:\n  us:\n    fixed:\n      per_share_usd: 0.01\n"
    loaded = s.load_settings(write(tmp_path, text))
    assert loaded.risk.risk_per_trade_pct == 0.5
    assert loaded.risk.max_open_positions == 3
    assert loaded.commissions.us.fixed.per_share_usd == 0.01
    assert loaded.commissions.us.fixed.min_per_order_usd == 1.00


def test_byte_order_mark_is_accepted(tmp_path):
    path = write(tmp_path, "account:\n  virtual_budget_usd: 8000\n", "utf-8-sig")
    assert s.load_settings(path).account.virtual_budget_usd == 8000


@pytest.mark.parametrize(
    "application, port", [("tws", 7497), ("gateway", 4002)]
)
def test_port_follows_the_application(application, port):
    loaded = s.parse_settings({"connection": {"application": application}})
    assert loaded.connection.port == port


@pytest.mark.parametrize(
    "section, name, value",
    [
        ("account", "mode", "live"),
        ("account", "virtual_budget_usd", 0),
        ("account", "virtual_budget_usd", float("inf")),
        ("connection", "application", "webapi"),
        ("connection", "host", ""),
        ("connection", "tws_port", 7496),
        ("connection", "gateway_port", 4001),
        ("connection", "tws_port", 70000),
        ("risk", "risk_per_trade_pct", 0),
        ("risk", "risk_per_trade_pct", -1),
        ("risk", "risk_per_trade_pct", "2"),
        ("risk", "risk_per_trade_pct", True),
        ("risk", "risk_per_trade_pct", float("nan")),
        ("risk", "daily_loss_limit_pct", 101),
        ("risk", "max_open_positions", 0),
        ("risk", "max_open_positions", 10**100),
        ("risk", "max_open_positions", 2.5),
        ("risk", "max_position_pct", None),
        ("commissions", "plan", "free"),
        ("commissions", "cost_warning_pct_of_risk", 0),
        ("canada", "block_api_orders", "no thanks"),
        ("data", "folder", ""),
    ],
)
def test_invalid_values_are_rejected(section, name, value):
    with pytest.raises(s.SettingsError) as error:
        s.parse_settings({section: {name: value}})
    assert len(error.value.problems) == 1
    assert error.value.problems[0].startswith(f"{section}.{name}: ")


def test_all_problems_are_reported_together(tmp_path):
    text = "account:\n  mode: live\nrisk:\n  max_open_positions: 0\n"
    path = write(tmp_path, text)
    with pytest.raises(s.SettingsError) as error:
        s.load_settings(path)
    message = str(error.value)
    assert str(path) in message
    assert "account.mode" in message
    assert "risk.max_open_positions" in message


@pytest.mark.parametrize(
    "text, expected",
    [
        ("risk:\n  risk_per_trade: 2\n", "unknown setting"),
        ("riks:\n  max_open_positions: 2\n", "unknown setting"),
        ("risk:\n", "expected indented"),
        ("- a list\n", "expected indented"),
        ("risk: [unclosed\n", "cannot read the file"),
        ("risk:\n  max_open_positions: 2\nrisk:\n  max_position_pct: 10\n",
         "appears twice"),
    ],
)
def test_faulty_files_are_rejected(tmp_path, text, expected):
    with pytest.raises(s.SettingsError, match=expected):
        s.load_settings(write(tmp_path, text))


@pytest.mark.parametrize(
    "name, limit, above",
    [
        ("risk_per_trade_pct", 2, 2.1),
        ("daily_loss_limit_pct", 6, 6.1),
        ("max_open_positions", 5, 6),
        ("max_position_pct", 50, 50.1),
    ],
)
def test_warning_limits(name, limit, above):
    at_limit = s.parse_settings({"risk": {name: limit}})
    assert s.check_warnings(at_limit) == []

    aggressive = s.parse_settings({"risk": {name: above}})
    warnings = s.check_warnings(aggressive)
    assert [warning.setting for warning in warnings] == [f"risk.{name}"]
    assert "above the warning limit" in warnings[0].message


def test_save_and_reload(tmp_path):
    changed = s.parse_settings(
        {
            "account": {"virtual_budget_usd": 12500.50},
            "connection": {"application": "gateway", "gateway_port": 4100},
            "risk": {"risk_per_trade_pct": 2.5},
            "canada": {"block_api_orders": False},
            "data": {"folder": r"C:\Données\marché"},
        }
    )
    path = tmp_path / "new folder" / "settings.yaml"
    s.save_settings(changed, path)
    assert s.load_settings(path) == changed
    assert list(path.parent.iterdir()) == [path]  # no temporary file left


def test_invalid_settings_are_not_saved(tmp_path):
    path = write(tmp_path, "account:\n  virtual_budget_usd: 8000\n")
    before = path.read_bytes()
    bad_risk = s.RiskSettings().model_copy(update={"max_open_positions": 0})
    bad = s.Settings().model_copy(update={"risk": bad_risk})
    with pytest.raises(s.SettingsError):
        s.save_settings(bad, path)
    assert path.read_bytes() == before


def test_command_creates_the_file_once(tmp_path, capsys):
    path = tmp_path / "settings.yaml"
    assert s.main(["--file", str(path), "--init"]) == 0
    assert path.read_bytes() == s.EXAMPLE_PATH.read_bytes()

    path.write_text("risk:\n  risk_per_trade_pct: 3\n", encoding="utf-8")
    assert s.main(["--file", str(path), "--init"]) == 0
    output = capsys.readouterr().out
    assert "was not changed" in output
    assert "Risk per trade is 3%" in output


def test_command_reports_invalid_settings(tmp_path, capsys):
    path = write(tmp_path, "account:\n  mode: live\n")
    assert s.main(["--file", str(path)]) == 1
    assert "account.mode" in capsys.readouterr().err
