# Simulator: import historical data

Run these commands from the project directory with the [virtual environment active](install.md).
The importer does not connect to IBKR.

1. Download or extract a MapleFrogStudio archive such as
   [DATA-2026-09](https://github.com/MapleFrogStudio/DATA-2026-09) into a local
   folder. The importer reads CSVs in that folder and its subfolders. The
   per-symbol `DATA/*.csv` files in the BroTraders checkout are a different format.
2. Set `data.historical` in [settings](settings.md) to the folder for
   `historical.db`. It defaults to `HISTDATA`, relative to the project directory.
3. Import the archive:

   ```powershell
   python -m brotools.data import --source "C:\MarketData\DATA-2026-09" --progress
   ```

   Omit `--source` to scan `data.folder`. Source CSVs are read-only inputs.
   Use `--settings PATH` before the subcommand to select a different settings file.

## What is stored

The database keeps one canonical bar per source exchange group, ticker, and UTC
minute. The importer takes market time from `Datetime`, using Eastern time when
no offset is supplied. The filename date is the collection date. It is stored
with the winning bar so overlaps with future imports can be resolved.

The latest collection date wins. If valid rows from the same collection date
disagree, the alphabetically first normalized OHLCV record wins. This tie-break
works without keeping filenames or losing rows. Missing bars are never filled in.

## Read the import output

The summary counts new bars, identical copies, conflicts, and rejected rows.
Conflicts are counted against the stored bar at the time each file is processed;
the count can include a newer row that replaces the stored value. A whole-file
failure counts as one failed file without estimating how many rows it held.
Diagnostics are written to the terminal, including conflict counts per affected
file and details for unreadable files or rejected rows. The importer does not
keep an issue log or import history on disk.

A **completed** run exits with `0`, a **partial** run with `2`, and a **failed**
run with `1`. An interruption rolls back the current file. Rerunning scans the
files again; already-present minutes do not create extra bars. An absent file
or row does not remove bars imported earlier.

## Move a legacy database

Close the old database and make sure the configured destination has no
`historical.db` yet. To move an older M3-T1 database without reading the original
CSVs again, run:

```powershell
python -m brotools.data migrate --from-db "C:\OldFolder\historical.db"
```

The command copies and verifies the canonical bars at the new location before
removing the old database, which contained source observations and import history.

## Inspect coverage

From the project directory, start the backend and frontend in separate
PowerShell windows with the virtual environment active:

```powershell
backend --simulated
```

```powershell
frontend
```

The simulated backend runs without TWS or IB Gateway. It leaves the paper
portfolio and journal alone and does not serve paper account or order routes.
Stop the simulated backend and run `backend` to return to IBKR paper.

Open [Data quality](http://localhost:8080/quality.html) in the browser.
The web client's home page opens Replay when the backend is simulated.

Choose up to 31 market dates, optionally filter by exchange and ticker, and
select **Show coverage**. Each known exchange uses its regular-session calendar
(US equity for AMEX, NASDAQ and NYSE; Toronto equity for TSX and TSXV).
Expected minutes count each globally observed ticker in the selected exchange
for every regular session in range, including dates with no bars. Holidays and
weekends have zero expected minutes; early closes have shorter sessions. Any
bars outside those hours are counted separately. An unsupported group shows
its observed bars with unknown expected coverage. Select a ticker to expand
its contiguous gaps; each range ends at the first minute outside the gap.

The browser uses `GET /api/historical/catalog` and
`GET /api/historical/quality?start=2026-09-01&end=2026-09-30`.

## Replay a day in the browser

On **Data quality**, select a ticker and choose **Replay day** next to a session
with bars. Or open [Replay](http://localhost:8080/replay.html) directly.
Check the exchange, ticker and market date, then choose **Open session**.

- **Play** and **Pause** control playback. **Step 1 minute** advances a paused
  session by one minute. Use **Set speed** to change the pacing (1× follows
  real time; 60× advances a simulated minute per second).
- The page shows the clock in Eastern time, coverage for the chosen session,
  and missing minutes so far. Only completed bars appear in the table.
- **Restart** returns to the same session’s open, paused, using the same bars.
  Playback stops automatically at the scheduled close.
- Tabs share the active session. If the stream disconnects, the page keeps the
  last view and reconnects automatically. The backend can keep playing while
  the browser is disconnected. Restarting the backend ends the active replay.

## Replay a day through the API

Run the backend with `--simulated`. Replay uses one shared session in the backend.
Opening another day replaces it. Send the configured local web origin (for example,
`Origin: http://localhost:8080`) with commands and WebSocket connections.

| Operation | Request |
|---|---|
| Open a paused session | `POST /api/replay` with `{"exchange":"NASDAQ","ticker":"ABCB","day":"2026-09-15"}` |
| Read the current session | `GET /api/replay` |
| Play, pause, step, or restart | `POST /api/replay/{session_id}/control` with `{"action":"step"}` (or `"play"`, `"pause"`, `"restart"`) |
| Change speed | Same control endpoint with `{"action":"speed","speed":60}`; allowed speeds are 0.5× to 600× |
| Subscribe or reconnect | `ws://localhost:8000/api/replay/stream` |

Replay starts paused at the scheduled open. `time` is simulated UTC time. Step
advances one minute while paused, even if there is no bar. A bar timestamp labels
the start of the minute; the bar becomes visible at its end. Playback ends at
the scheduled close. Pausing or changing speed resets the wait for the next
minute. Unsupported exchanges, holidays and sessions with no bars cannot open.

Restart uses the same pinned bars, even if an import ran in the meantime, and
returns a new `session_id`. The API rejects commands for a previous session.
The stream sends snapshots with increasing `sequence` numbers and the current
`session_id`, including all bars revealed so far. A reconnect receives a fresh
snapshot; use it to replace the previous view. Slow clients can skip intermediate
snapshots without losing bars. Before a session is open, stream snapshots have
`data: null`.
