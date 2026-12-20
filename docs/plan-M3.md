# Plan: M3 Simulator

Status: M3-T1 through M3-T4 implemented. Milestone acceptance is pending review.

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
| Identity and time | Key each normalized minute bar by source exchange group, ticker, and UTC minute. The source group identifies the data series, not a broker-qualified listing. Use `Datetime` for the actual trading date, and the filename date only as collection metadata. Honor explicit offsets and interpret naive timestamps as Eastern market time. Report ambiguous or unrecognized timestamps as rejected rows. |
| Duplicate policy | Compare normalized OHLCV values. For conflicts, keep the latest filename collection date; a tie uses lexical order of the normalized OHLCV. This lets the importer make the same decision without keeping source rows or filenames. A malformed row cannot displace a valid bar. |
| Local storage | Use SQLite at `data.historical` (default `HISTDATA`), separate from `portfolio.db`. Stream CSV input and commit canonical bars a file at a time. Retain the winning collection date for later overlaps. Emit diagnostics and counts during the run, without persisting source observations, issue records or run history. A rerun may scan rows again but cannot add a second bar for the same minute. |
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
  partial and failed runs. Emit invalid-row details and file-level conflict counts as
  import diagnostics. Migrate existing canonical bars directly into `data.historical`.
- **Done when:** A real month imports without modifying its source files, the summary
  reconciles read rows with added, duplicate, conflicting and rejected rows,
  and an unchanged reimport leaves canonical bars unchanged.
- **Tests:** Filename month rollover; offset and naive timestamps; header and row errors;
  zero volume; cross-file and cross-run conflicts in either import order; deterministic
  tie-break; migration without rereading CSVs; interrupted import and retry.
- **User documentation:** `docs/user/simulator.md` for the source folder, import command,
  summaries, and conflict rules.
- **Initial verification:** Imported all 463 files from `DATA-2026-10` (2.45 GB)
  with the original revision-retaining importer, before moving the canonical bars
  into the compact store.
  The naive timestamps in the October 1 samples ran from 09:30 through 15:59 on
  September 30. The full archive covered September 30 through October 30:
  23,494,650 rows yielded 17,606,269 canonical bars, 5,621,577 identical copies,
  266,804 conflicts and no rejected rows. Resuming after an interruption processed
  the remaining 347 files in about 16 minutes and produced a 3.88 GB database.
  The next run took 14 seconds, skipped all 463 unchanged files, and left the
  source files and all counts unchanged.
- **Compact store:** Moved all 17,606,269 October archive bars directly into
  `HISTDATA/historical.db` without reimporting the October CSVs. Removed the
  legacy database after verifying the copy.
- **September import:** Imported all 449 files from `DATA-2026-09`, adding
  15,954,937 canonical bars with zero rejected rows and no failed files. The
  3.72 GB database passed SQLite's quick check and held 33,561,206 bars from
  August 31 through October 30, including all 17,606,269 migrated bars.

### M3-T2 Coverage analysis and browser quality view

- **PRD:** [§4 Architecture and interface](PRD.md#4-architecture-and-interface), [§13.1 Own minute data](PRD.md#131-own-minute-data-optional-low-quality).
- **Branch:** `Fresh/feature/M3-T2-data-quality`
- **Depends on:** M3-T1.
- **Scope:** Add backend queries for selectable date ranges, exchange groups and tickers.
  Reuse `src/brotools/calendar/` and `exchange-calendars` for supported schedules:
  start with the existing US equity calendar and use a verified Canadian schedule
  where the source group maps to it. Report missing sessions, contiguous minute gaps,
  and rows outside regular hours separately. Show a browser summary with drill-down
  into gaps in the stored data. Import errors and duplicate/conflict counts are
  available in the import output. The browser reads through the API and does not
  parse source files. Make quality available without TWS.
- **Done when:** The user can filter the imported month by day, ticker and exchange,
  distinguish an empty expected session from a holiday, and inspect a gap.
- **Tests:** Sparse and wholly absent sessions; holiday, early close and daylight-saving
  boundaries; unknown calendar; filtered totals.
- **User documentation:** Explain coverage denominators and unknown coverage
  in `docs/user/simulator.md`.
- **Verification:** Queried all five exchange groups for September. In Chrome,
  filtering to NASDAQ `ABCB` on September 15 showed 235 of 390 expected minutes
  and expanded 84 gaps.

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
- **Verification:** Opened the imported NASDAQ `ABCB` session for September 15
  in simulated mode. The API and WebSocket started paused at 09:30 ET, and five
  one-minute steps revealed four completed bars and no fabricated gap bar.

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
- **Verification:** In Chrome with the simulated backend, opened NASDAQ `ABCB`
  on September 15 from Data quality. Tested play, pause, step across a gap,
  speed change, WebSocket reconnect and restart. Both playback and stepping
  stopped at 16:00 ET and produced the same 235 bars for 390 minutes. The paper
  portfolio and journal were unchanged. The regression suite passed 450 tests.

## 4. Milestone acceptance

1. Import a real monthly archive such as `DATA-2026-10`. Record file and row counts,
   imported date range, elapsed time, and database size. Confirm the archive is
   unchanged, then reimport and confirm no canonical bars are added.
2. Use a small fixture with a cross-file duplicate, a conflicting value, an invalid
   row, a missing minute and a missing session. Verify the winning value and import
   diagnostics, then verify gaps and coverage in both the fixture and the real archive.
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
