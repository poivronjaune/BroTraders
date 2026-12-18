"""M0-T3: application log, settings history and start-up warnings."""

import logging
import subprocess
import sys
from datetime import UTC, datetime

import pytest

from brotools.calendar import Clock
from brotools.common import history, logs, settings as s, startup

NOW = datetime(2026, 12, 7, 14, 30, tzinfo=UTC)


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
def folder(tmp_path):
    return tmp_path / "LOGS"


@pytest.fixture
def file(tmp_path):
    return tmp_path / "settings.yaml"


def log_text(folder):
    return (folder / logs.LOG_NAME).read_text(encoding="utf-8")


def risk(value):
    return s.parse_settings({"risk": {"risk_per_trade_pct": value}})


def test_first_record_holds_every_setting(folder):
    changes = history.record_changes(s.Settings(), folder, clock=FixedClock())
    names = {change.setting for change in changes}
    assert {"risk.risk_per_trade_pct", "commissions.us.fixed.per_share_usd",
            "canada.block_api_orders", "log.level"} <= names
    assert all(change.old is None for change in changes)
    assert history.read_history(folder) == changes


def test_a_change_records_time_old_and_new(folder):
    first = history.record_changes(s.Settings(), folder)
    changes = history.record_changes(risk(1.5), folder, clock=FixedClock())
    assert changes == [history.Change(
        "2026-12-07T14:30:00+00:00", "risk.risk_per_trade_pct", 1.0, 1.5, "file"
    )]
    assert history.read_history(folder) == first + changes


def test_no_change_records_nothing(folder):
    history.record_changes(s.Settings(), folder)
    path = folder / history.HISTORY_NAME
    before = path.read_bytes()
    assert history.record_changes(s.Settings(), folder) == []
    assert path.read_bytes() == before


def test_damaged_files_do_not_stop_the_record(folder):
    history.record_changes(s.Settings(), folder)
    count = len(history.read_history(folder))
    with (folder / history.HISTORY_NAME).open("ab") as damaged:
        damaged.write(b'{"time": "cut sho')
    (folder / history.LAST_NAME).write_text("not json", encoding="utf-8")
    again = history.record_changes(s.Settings(), folder)
    assert len(again) == count
    assert len(history.read_history(folder)) == 2 * count  # bad line skipped


def test_saving_separates_hand_edits_from_platform_changes(file, folder):
    file.write_text("risk:\n  max_open_positions: 2\n", encoding="utf-8")
    history.record_changes(s.load_settings(file), folder)
    file.write_text("risk:\n  max_open_positions: 4\n", encoding="utf-8")

    new = s.parse_settings(
        {"risk": {"max_open_positions": 4, "risk_per_trade_pct": 0.5}}
    )
    changes = history.save_and_record(new, file, folder)

    assert [(c.setting, c.old, c.new, c.source) for c in changes] == [
        ("risk.risk_per_trade_pct", 1.0, 0.5, "platform")
    ]
    hand = history.read_history(folder)[-2]
    assert (hand.setting, hand.old, hand.new, hand.source) == (
        "risk.max_open_positions", 2, 4, "file"
    )
    assert s.load_settings(file) == new


def test_saving_does_not_overwrite_an_invalid_file(file, folder):
    file.write_text("account:\n  mode: live\n", encoding="utf-8")
    before = file.read_bytes()
    with pytest.raises(s.SettingsError):
        history.save_and_record(s.Settings(), file, folder)
    assert file.read_bytes() == before


def test_start_explains_how_to_create_missing_settings(file, folder):
    assert startup.start(file, folder) == s.Settings()
    assert not file.exists()
    text = log_text(folder)
    assert "using built-in defaults" in text
    assert f'python -m brotools.common.settings --init --file "{file}"' in text


def test_start_logs_and_records_changes(file, folder):
    startup.start(file, folder)
    assert "Recorded" in log_text(folder)
    assert "WARNING" not in log_text(folder)

    file.write_text("risk:\n  risk_per_trade_pct: 3\n", encoding="utf-8")
    startup.start(file, folder)
    text = log_text(folder)
    assert "risk.risk_per_trade_pct from 1.0 to 3.0" in text
    assert "above the warning limit of 2%" in text


def test_override_warns_at_every_start(file, folder):
    file.write_text("canada:\n  block_api_orders: false\n", encoding="utf-8")
    startup.start(file, folder)
    startup.start(file, folder)
    lines = [line for line in log_text(folder).splitlines()
             if "Canadian marketplace block is OFF" in line]
    assert len(lines) == 2
    assert all("WARNING" in line for line in lines)


def test_warnings_stay_at_warning_level(file, folder):
    file.write_text(
        "canada:\n  block_api_orders: false\nlog:\n  level: warning\n",
        encoding="utf-8",
    )
    startup.start(file, folder)
    assert "block is OFF" in log_text(folder)
    assert "Account mode" not in log_text(folder)


def test_invalid_settings_are_logged_and_not_recorded(file, folder):
    file.write_text("account:\n  mode: live\n", encoding="utf-8")
    assert startup.main(["--file", str(file), "--logs", str(folder)]) == 1
    assert "account.mode" in log_text(folder)
    assert history.read_history(folder) == []


def test_logging_twice_does_not_duplicate_lines(folder):
    logs.setup_logging(folder)
    logs.setup_logging(folder)
    logging.getLogger("brotools.test").info("once")
    assert log_text(folder).count("once") == 1


def test_log_rotates(folder, monkeypatch):
    monkeypatch.setattr(logs, "MAX_BYTES", 200)
    logs.setup_logging(folder)
    for number in range(20):
        logging.getLogger("brotools.test").info("message %d", number)
    assert (folder / f"{logs.LOG_NAME}.1").exists()


def test_history_command(file, folder, capsys):
    arguments = ["--logs", str(folder)]
    assert history.main(arguments) == 0
    assert "No settings history yet" in capsys.readouterr().out
    history.record_changes(s.Settings(), folder)
    history.record_changes(risk(2), folder)
    assert history.main(arguments + ["--last", "1"]) == 0
    assert "risk.risk_per_trade_pct: 1.0 -> 2.0  [file]" in capsys.readouterr().out


def test_command_run_as_a_user_runs_it_writes_the_log(file, folder):
    # Run in a new process: only there is the module's __name__ "__main__".
    result = subprocess.run(
        [sys.executable, "-m", "brotools.common.startup",
         "--file", str(file), "--logs", str(folder)],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stderr
    for expected in ("starting", "Recorded", "Account mode: paper"):
        assert expected in log_text(folder)
        assert expected in result.stderr
