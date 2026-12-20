from fastapi.testclient import TestClient

from brotools.api.app import create_app
from brotools.common.settings import ApiSettings
from brotools.data.csv_source import utc_minute
from brotools.data.historical import HistoricalStore


def test_simulated_quality_api(tmp_path, monkeypatch):
    path = tmp_path / "historical.db"
    settings = tmp_path / "settings.yaml"
    settings.write_text(f"data:\n  historical: {tmp_path.as_posix()}\n", encoding="utf-8")

    def no_paper_runtime(*args, **kwargs):
        raise AssertionError("simulated startup opened the paper runtime")

    monkeypatch.setattr("brotools.api.app.AccountRuntime", no_paper_runtime)
    app = create_app(ApiSettings(), settings, simulated=True)
    with TestClient(app, base_url="http://localhost:8000") as client:
        assert client.get("/api/status").json()["account_mode"] == "simulated"
        assert client.get("/api/account").status_code == 404
        assert client.get("/api/historical/catalog").status_code == 404
        assert not path.exists()
        with HistoricalStore(path) as store, store.db:
            store.db.executemany("INSERT INTO series VALUES (?, ?, ?)", [
                (1, "NYSE", "ABC"), (2, "NYSE", "XYZ"), (3, "TSXV", "ABC"), (4, "OTHER", "ABC"),
            ])
            store.db.executemany("INSERT INTO bars VALUES (?, ?, '1,1,1,1,0', 20261201)", [
                (1, utc_minute("2026-11-27 09:29")), (1, utc_minute("2026-11-27 09:30")),
                (1, utc_minute("2026-11-27 09:32")), (1, utc_minute("2026-11-27 13:00")),
                (2, utc_minute("2026-11-25 09:30")),
                (3, utc_minute("2026-11-26 09:30")), (4, utc_minute("2026-11-27 09:30")),
            ])
        catalog = client.get("/api/historical/catalog").json()
        assert catalog["first_day"] == "2026-11-25"
        assert catalog["last_day"] == "2026-11-27"
        assert catalog["groups"][0]["tickers"] == ["ABC", "XYZ"]
        query = "/api/historical/quality"
        assert client.get(query, params={"start": "2026-01-01", "end": "2026-02-01"}).status_code == 422
        report = client.get(query, params={"start": "2026-11-26", "end": "2026-11-27"}).json()
        rows = {(row["exchange"], row["day"]): row for row in report["days"]}
        assert rows["NYSE", "2026-11-26"]["session"] == "closed"
        assert rows["NYSE", "2026-11-26"]["missing_sessions"] == 0
        early = rows["NYSE", "2026-11-27"]
        assert (early["expected"], early["missing"], early["missing_sessions"], early["outside_session"]) == (
            420, 418, 1, 2,
        )
        assert rows["TSXV", "2026-11-26"]["expected"] == 390
        assert rows["OTHER", "2026-11-27"]["expected"] is None
        selected = client.get(query, params={
            "start": "2026-11-27", "end": "2026-11-27", "exchange": "nyse", "ticker": "abc",
        }).json()
        day, = selected["days"]
        assert day["expected"] == 210
        assert [gap["minutes"] for gap in day["gaps"]] == [1, 207]
        assert day["gaps"][0]["start"].startswith("2026-11-27T14:31")
        assert selected["totals"][0]["regular"] == 2
