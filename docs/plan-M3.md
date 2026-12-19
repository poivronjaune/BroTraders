# Plan: M3 Simulator

Status: draft for review. Implementation starts with M3-T1.

## 1. Outcome

Import a locally downloaded month of raw minute bars, see what was rejected or
deduplicated and where coverage is incomplete, then replay a selected trading day
in the browser with play, pause, step, and speed controls. Replay runs against
historical market time with TWS and IB Gateway closed, even on a weekend.

M3 delivers **simulated market time and prices**. The account ledger, order and
fill simulation, and fault injection in the [simulator design](simulator.md)
are follow-up work. The M2 paper path stays separate. M2's supervised IBKR
acceptance is still pending and is tracked in the
[M2 plan](plan-M2.md#5-acceptance-on-ibkr-paper) and [M2-T6 plan](plan-M2-trailing-stop.md#acceptance).
Import, quality, and replay development can proceed offline.

## 2. Working defaults for review

| Topic | Proposed M3 default |
|---|---|
| Input | A configured local folder containing the [MapleFrogStudio monthly CSV format](PRD.md#131-own-minute-data-optional-low-quality). Read raw files in place and leave them untouched. Direct GitHub retrieval is optional follow-up work; local downloads are enough to run M3 offline. The per-symbol `DATA/*.csv` files in this checkout use a different schema. |
| Identity and time | Key each normalized minute bar by source exchange group, ticker, and UTC minute. The source group identifies the data series, not a broker-qualified listing. Use `Datetime` for the actual trading date, and the filename date only as collection metadata. Honor explicit offsets; confirm the timezone for naive timestamps against a real archive before settling the parser default. Reject ambiguous or unrecognized inputs with a recorded reason. |
| Duplicate policy | Compare normalized OHLCV values. Merge identical copies while counting them and retaining provenance. For conflicting valid rows, keep the latest filename collection date; for a tie, the lexicographically first source-relative path, then earliest row number wins. Keep both values, both sources, and the decision in the issue log. Apply the same rule across files and import runs, independent of scan order. A malformed row cannot displace a valid bar. |
| Local storage | Start with a dedicated SQLite database under the configured data directory, separate from `portfolio.db`. Benchmark a representative month before adding dependencies or splitting storage. Stream CSV input, track source revisions across runs and make a file's bars, provenance and issues visible atomically. An unchanged rerun may record a new run summary, but must not add bars or duplicate issue records. A changed file is a new revision: on a successful import, replace its prior active contribution and preserve audit history. |
| Quality baseline | Count missing minutes against regular-session calendars, including holidays and early closes. Report observed versus expected minutes per session and data series, and roll up by exchange group and day. Show zero-bar sessions inside the requested date range for selected series observed in the dataset; no claim about tickers never seen in the source. Keep unsupported exchange/calendar mappings visible as unknown coverage. A missing bar stays missing; it is not evidence of no trading. |
| Replay | Start with one selected series and one regular session. Treat `Datetime` as the start of a minute bar, subject to confirmation against the archive, and reveal completed OHLCV only at the end of that minute. Step advances one scheduled minute, including an empty one. Pause freezes market time; speed changes wall-clock pacing only. Restart starts the same snapshot over, paused; no automatic jump to another day. |

## 3. Tasks

### M3-T1 Local import, duplicate management, and error log

- **PRD:** [§6.1 Simulator](PRD.md#61-simulator-milestone-m3), [§13 Historical data](PRD.md#13-historical-data).
- **Branch:** `Fresh/feature/M3-T1-data-import`
- **Depends on:** M2 code baseline; independent of a running broker.
- **Scope:** First inspect representative monthly CSVs to confirm headers, timestamp and
  minute labeling conventions, exchange group naming (including file parts), and price
  and volume encoding. Then add a local import command and a storage/query interface
  in `src/brotools/data/`. Validate required headers, ticker, minute alignment, finite
  positive OHLC with consistent bounds, and nonnegative volume. Ignore empty `Adj Close`
  for this format. Continue with valid rows and files where possible; report completed,
  partial and failed runs. Store file, row number, ticker and timestamp when available,
  issue type, and action taken. Keep identical-copy counts by source and series; retain
  row-level details for invalid rows and conflicts. Keep discovered files and run
  outcomes distinguishable from quantitative coverage.
- **Done when:** A real month imports without modifying its source files, the summary
  reconciles received rows with accepted, duplicate, conflicting and rejected rows,
  and an unchanged reimport leaves canonical bars and issue totals unchanged.
- **Tests:** Filename month rollover; offset and naive timestamps; header and row errors;
  zero volume; cross-file and cross-run conflicts in either import order; deterministic
  tie-break; changed-file replacement; interrupted import and retry.
- **User documentation:** `docs/user/simulator.md` for the source folder, import command,
  summaries, and conflict rules.

### M3-T2 Coverage analysis and browser quality view

- **PRD:** [§4 Architecture and interface](PRD.md#4-architecture-and-interface), [§13.1 Own minute data](PRD.md#131-own-minute-data-optional-low-quality).
- **Branch:** `Fresh/feature/M3-T2-data-quality`
- **Depends on:** M3-T1.
- **Scope:** Add backend queries for selectable date ranges, exchange groups and tickers.
  Reuse `src/brotools/calendar/` and `exchange-calendars` for supported schedules:
  start with the existing US equity calendar and use a verified Canadian schedule
  where the source group maps to it. Report missing sessions, contiguous minute gaps,
  invalid rows, duplicate and conflict counts, and rows outside regular hours separately.
  Show a browser summary with drill-down to source files, gaps and import issues,
  including file-level failures that have no ticker or timestamp. The browser reads
  through the API and does not parse source files. Make quality available without TWS.
- **Done when:** The user can filter the imported month by day, ticker and exchange,
  distinguish an empty expected session from a holiday, and inspect the evidence
  behind a conflict or a gap.
- **Tests:** Sparse and wholly absent sessions; holiday, early close and daylight-saving
  boundaries; unknown calendar; filtered totals and issue pagination.
- **User documentation:** Explain coverage denominators, unknown coverage and issue details
  in `docs/user/simulator.md`.

### M3-T3 Simulated clock and replay service

- **PRD:** [§4 Architecture and interface](PRD.md#4-architecture-and-interface), [§6.1 Simulator](PRD.md#61-simulator-milestone-m3).
- **Branch:** `Fresh/feature/M3-T3-simulated-clock-replay`
- **Depends on:** M3-T1; use the session-calendar support from M3-T2.
- **Scope:** Implement the existing `Clock.now()` / `sleep_until()` contract in
  `src/brotools/calendar/clock.py` for simulated UTC time. Open a replay paused at
  session open using a consistent snapshot of the selected day's bars so later imports
  cannot change a running or restarted replay. Reject an unsupported or wholly empty
  session with a clear reason. Serialize play, pause, step, speed and restart commands;
  step is available while paused. Use a monotonic wall clock only to pace playback.
  Finish at the scheduled close and cancel or release pending clock waits when a
  session is replaced or shut down. Expose state and commands via the backend, plus
  a replay stream with session identity and sequence numbers so clients can recover
  via a fresh state and already-revealed bars after a disconnect.
- **Done when:** The same snapshot emits the same ordered bars and simulated timestamps
  at every speed and when stepped. Gaps advance simulated time without publishing
  invented prices, and a client never receives a future bar.
- **Tests:** Paused time, gap stepping, `sleep_until()` across a gap, speed changes,
  concurrent controls, early-close end, restart, reconnect and shutdown. Use controlled
  pacing so correctness checks do not need real-time sleeps.
- **User documentation:** Document the replay API controls and time semantics in
  `docs/user/simulator.md` for use before the browser controls land.

### M3-T4 Browser replay and milestone acceptance

- **PRD:** [§4 Architecture and interface](PRD.md#4-architecture-and-interface), [§6.1 Simulator](PRD.md#61-simulator-milestone-m3), [§17 Build order](PRD.md#17-build-order-and-workflow).
- **Branch:** `Fresh/feature/M3-T4-browser-replay`
- **Depends on:** M3-T2 and M3-T3.
- **Scope:** Finish an explicit offline startup mode that never starts the IBKR runtime
  or enables paper-order routes. Add a link from the quality view into a separate
  replay page using the existing plain web client. Show the selected series, source,
  coverage, simulated time, most recent completed bars, gaps and playback state.
  Label the offline screens **Simulated**. Keep the existing localhost, Host and
  allowed-Origin checks on the replay API and stream. Keep the normal paper startup
  on `RealClock` and its existing account and journal path.
- **Done when:** The browser can run the complete acceptance checklist below with no
  IBKR client running, and the existing M2 tests still pass.
- **Tests:** Offline startup makes no IBKR connection attempt; paper-order endpoints
  cannot submit in offline mode; unauthorized origins are refused; browser selection,
  controls, missing-data feedback and reconnect work through public APIs.
- **User documentation:** Add simulator startup and browser instructions to
  `docs/user/simulator.md` and link from `docs/user/README.md`.

## 4. Milestone acceptance

1. Import a real monthly archive such as `DATA-2026-10`. Record file and row counts,
   imported date range, elapsed time, and database size. Confirm the archive is
   unchanged, then reimport and compare canonical counts and issue totals.
2. Use a small fixture with a cross-file duplicate, a conflicting value, an invalid
   row, a missing minute and a missing session. Verify the winning value and its
   provenance in the issue view, then verify gaps and coverage in both the fixture
   and the real archive.
3. With TWS and IB Gateway closed, start in simulated mode, open a sparse trading day,
   and play, pause, step through a gap, change speed, reconnect the browser and
   restart. Confirm labels and times, compare the emitted bars across runs, and
   confirm playback ends at session close without invented or future bars.
4. Run the existing regression suite and verify simulated startup leaves the paper
   portfolio and journal untouched. Record supervised IBKR paper checks separately.

## 5. Branches and versions

Follow [project practices](practices.md). Implement one task per branch; the user
reviews and merges each into `NewStart`. Apply version bumps in merge order under
[PRD §18.1](PRD.md#181-version-numbers), accounting for the pending M2 acceptance bump.
