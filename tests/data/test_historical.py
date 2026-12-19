import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, date, datetime

import pytest

from brotools.data import historical
from brotools.data.__main__ import main
from brotools.data.csv_source import utc_minute
from brotools.data.historical import HistoricalStore
from brotools.data.migrate import move_legacy_database

HEADER = "Datetime,Ticker,Adj Close,Close,High,Low,Open,Volume\n"
STAMP = "2026-09-30 09:30:00"


def csv_path(folder, name, *rows):
    path = folder / name
    path.write_text(HEADER + "".join(row + "\n" for row in rows), encoding="utf-8")
    return path


def row(volume="0", *, timestamp=STAMP, ticker="EXM", opened="10"):
    return f"{timestamp},{ticker},,10.01,11,9,{opened},{volume}"


def bars(store, exchange="NASDAQ", ticker="EXM"):
    return list(store.bars(
        exchange, ticker, datetime(2026, 9, 30, 13, 30, tzinfo=UTC),
        datetime(2026, 9, 30, 14, tzinfo=UTC),
    ))


def test_real_format_month_rollover_exact_prices_and_streamed_issues(tmp_path):
    source = tmp_path / "CSV"
    source.mkdir()
    first = csv_path(
        source, "nasdaq1-2026-10-01.csv", row(opened="1.0E+1"),
        row(opened="10.00000000000000000001"), row(ticker="X Y"), row(volume="NaN"),
        row(opened="12"), row(timestamp="2026-09-30 09:30:01"),
        f"{STAMP},EXM",
    )
    csv_path(source, "nasdaq2-2026-10-01.csv", row(
        "0.0", timestamp="2026-09-30T13:30:00Z", opened="10.00000000000000000001",
    ))
    csv_path(source, "tsxv1-2026-10-01.csv", row("100.0"))
    (source / "amex1-2026-10-01.csv").write_text("date,open\n", encoding="utf-8")
    (source / "per-symbol.csv").write_text("date,open\n", encoding="utf-8")
    original = first.read_bytes()

    with HistoricalStore(tmp_path / "history.db") as store:
        issues = []
        summary = store.import_folder(source, issues.append)
        assert summary.status == "partial"
        assert (summary.files, summary.failed) == (5, 2)
        assert (summary.rows, summary.added, summary.identical, summary.conflicts, summary.rejected) == (
            9, 2, 1, 1, 5,
        )
        assert summary.first_day == summary.last_day == date(2026, 9, 30)
        selected, = bars(store)
        assert selected["timestamp"] == "2026-09-30T13:30:00+00:00"
        assert selected["open"] == "10.00000000000000000001"
        assert len(bars(store, "TSXV")) == 1
        assert [issue["kind"] for issue in issues].count("invalid_row") == 5
        assert [issue["kind"] for issue in issues].count("file_error") == 2
        assert [issue["kind"] for issue in issues].count("conflict") == 1

        second = store.import_folder(source)
        assert (second.added, second.identical, second.conflicts, second.rejected) == (0, 3, 1, 5)
        assert bars(store) == [selected]
        assert {record[0] for record in store.db.execute(
            "SELECT name FROM sqlite_schema WHERE type = 'table'"
        )} == {"bars", "series"}
    assert first.read_bytes() == original


@pytest.mark.parametrize("newest_first", [True, False])
def test_overlapping_archives_keep_newest_collection_independent_of_order(tmp_path, newest_first):
    older, newer = tmp_path / "older", tmp_path / "newer"
    older.mkdir()
    newer.mkdir()
    csv_path(older, "nasdaq1-2026-09-30.csv", row("111"))
    csv_path(newer, "nasdaq2-2026-10-02.csv", row("222"))
    with HistoricalStore(tmp_path / "history.db") as store:
        for source in (newer, older) if newest_first else (older, newer):
            store.import_folder(source)
        assert bars(store)[0]["volume"] == "222"


def test_equal_collection_dates_use_stable_values_instead_of_source_path(tmp_path):
    csv_path(tmp_path, "nasdaq1-2026-10-01.csv", row("9"), row("7"))
    csv_path(tmp_path, "nasdaq2-2026-10-01.csv", row("8"))
    with HistoricalStore(tmp_path / "history.db") as store:
        assert store.import_folder(tmp_path).conflicts == 2
        assert bars(store)[0]["volume"] == "7"
        assert store.import_folder(tmp_path).added == 0


def test_concurrent_imports_cannot_publish_two_copies(tmp_path):
    csv_path(tmp_path, "nasdaq1-2026-10-01.csv", row())
    database = tmp_path / "history.db"

    def import_once():
        with HistoricalStore(database) as store:
            return store.import_folder(tmp_path)

    with HistoricalStore(database), ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(import_once)
        second = pool.submit(import_once)
    assert sorted(run.added for run in (first.result(), second.result())) == [0, 1]


def test_fatal_csv_error_rolls_back_file(tmp_path, monkeypatch):
    monkeypatch.setattr(historical, "BATCH_SIZE", 1)
    malformed = csv_path(tmp_path, "nasdaq1-2026-10-01.csv", row(), '"unfinished')
    csv_path(tmp_path, "nasdaq1-2026-10-02.csv", row("4", timestamp="2026-09-30 09:31:00"))
    with HistoricalStore(tmp_path / "history.db") as store:
        issues = []
        summary = store.import_folder(tmp_path, issues.append)
        assert (summary.status, summary.rows, summary.failed) == ("partial", 1, 1)
        assert [bar["timestamp"] for bar in bars(store)] == ["2026-09-30T13:31:00+00:00"]
        issue, = issues
        assert (issue["path"], issue["line"]) == (malformed.name, 3)


def test_interrupted_file_can_retry_without_double_import(tmp_path, monkeypatch):
    monkeypatch.setattr(historical, "BATCH_SIZE", 1)
    csv_path(tmp_path, "nasdaq1-2026-10-02.csv", row("2", ticker="DONE"))
    csv_path(tmp_path, "nasdaq1-2026-10-01.csv", row("1"), row("2", timestamp="2026-09-30 09:31:00"))
    original = historical.read_rows

    def interrupted(file):
        for record in original(file):
            yield record
            if record[1] == "EXM":
                raise KeyboardInterrupt

    with HistoricalStore(tmp_path / "history.db") as store:
        with monkeypatch.context() as changed:
            changed.setattr(historical, "read_rows", interrupted)
            with pytest.raises(KeyboardInterrupt):
                store.import_folder(tmp_path)
        assert len(bars(store, ticker="DONE")) == 1
        assert bars(store) == []
        summary = store.import_folder(tmp_path)
        assert (summary.added, summary.identical) == (2, 1)


@pytest.mark.parametrize("timestamp", [
    "2026-03-08 02:30:00", "2026-11-01 01:30:00", "2026-09-30", "2026-09-30 09:30:30",
    "2026-09-30T09:30:00+00:99",
])
def test_rejects_ambiguous_nonexistent_or_misaligned_minutes(timestamp):
    with pytest.raises(ValueError):
        utc_minute(timestamp)


def test_explicit_offsets_resolve_fall_dst():
    assert utc_minute("2026-11-01T01:30:00-05:00") - utc_minute("2026-11-01T01:30:00-04:00") == 60
    assert utc_minute("2026-12-01 09:30") == utc_minute("2026-12-01T14:30Z")


def test_cli_reads_default_source_and_writes_to_historical_folder(tmp_path, capsys):
    source = tmp_path / "source"
    source.mkdir()
    csv_path(source, "nasdaq1-2026-10-01.csv", row(), row(volume="-1"))
    settings = tmp_path / "settings.yaml"
    target = tmp_path / "database"
    settings.write_text(
        f"data:\n  folder: {source.as_posix()}\n  historical: {target.as_posix()}\n", encoding="utf-8",
    )
    assert main(["--settings", str(settings), "import"]) == 2
    captured = capsys.readouterr()
    assert "1 rejected" in captured.out
    assert (target / "historical.db").is_file()
    assert not (source / "historical.db").exists()
    issue = json.loads(captured.err)
    assert (issue["kind"], issue["line"]) == ("invalid_row", 3)


def legacy_db(path):
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            CREATE TABLE series (id, exchange, ticker);
            INSERT INTO series VALUES (4, 'NASDAQ', 'EXM');
            CREATE TABLE bars (series_id, minute, revision_id, line);
            CREATE TABLE observations (revision_id, line, ohlcv);
            CREATE TABLE revisions (id, source_id);
            INSERT INTO revisions VALUES (1, 1);
            CREATE TABLE sources (id, collection_date);
            INSERT INTO sources VALUES (1, '2026-10-01');
            CREATE TABLE import_runs (id);
            INSERT INTO import_runs VALUES (1);
            INSERT INTO observations VALUES (1, 2, '1E1,11,9,10.01,222'), (1, 3, '1E1,11,9,10.01,333');
        """)
        with db:
            db.execute("INSERT INTO bars VALUES (4, ?, 1, 2)", (utc_minute(STAMP),))


def test_migration_moves_only_canonical_bars(tmp_path):
    source = tmp_path / "legacy.db"
    target = tmp_path / "new" / "historical.db"
    legacy_db(source)
    assert move_legacy_database(source, target) == 1
    assert not source.exists()
    with HistoricalStore(target) as store:
        assert bars(store)[0]["volume"] == "222"
        assert {record[0] for record in store.db.execute(
            "SELECT name FROM sqlite_schema WHERE type = 'table'"
        )} == {"bars", "series"}
        csv_path(tmp_path, "nasdaq1-2026-09-30.csv", row("99"))
        assert store.import_folder(tmp_path).added == 0
        assert bars(store)[0]["volume"] == "222"


def test_migration_does_not_overwrite_a_destination(tmp_path):
    source, target = tmp_path / "legacy.db", tmp_path / "historical.db"
    legacy_db(source)
    target.write_bytes(b"existing destination")
    with pytest.raises(FileExistsError):
        move_legacy_database(source, target)
    assert source.exists()
    assert target.read_bytes() == b"existing destination"
