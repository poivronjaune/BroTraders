# Plan: M4 Market Scans

Status: M4-T1 and M4-T2 implemented. M4-T1 was probed in read-only IBKR paper; live quote
access is pending market-data entitlements. M4 does not depend on supervised M2 order acceptance.

## 1. Outcome

From **Scans** in the browser, run a scan for qualified US stocks and ETFs using a symbol
watchlist, an IBKR scan type, or both. Browse the full catalog advertised by the connected TWS
or IB Gateway, favorite scan types, and save configured scans as named profiles. See why each
candidate matched, failed or could not be evaluated, and reopen runs offline. Capture a
scheduled opening snapshot for M5 Gap-Up Momentum. Scans never create proposals or send orders.

## 2. Design and working defaults

- **Watchlist, favorites and profiles.** The watchlist holds qualified listings. Favorites
  are shortcuts to catalog scan types. A profile stores the candidate sources, instrument and
  location selection, and filter settings. Keep favorites visible if a code stops being
  advertised. Mark unsupported combinations as unavailable and explain why.
- **Candidate sources and filters.** Use the IBKR scan code and compatible IBKR-side filters
  to narrow the broker's ranked shortlist. Only push down filters when their meaning matches
  the intended selection. Qualify listings, apply exclusions, and merge by contract ID,
  retaining source membership and IBKR rank. Apply the same backend filters to every source.
  Show when the IBKR result limit is reached; the shortlist does not represent full-market
  coverage.
- **Measurements.** Record the price used and its source. Compute percentage gap against the
  prior regular-session close and percentage spread as `(ask - bid) / midpoint × 100`. Use
  completed regular sessions for average daily volume (proposed default: 20), and sum trade
  volume from 04:00 ET to the earlier of the scan cutoff or regular open for pre-market volume.
  Confirm provider timestamps, adjustment conventions and volume coverage. Require a fresh,
  valid two-sided quote for spread and enough observed data for volume filters. Distinguish a
  measured zero from unknown. The [Gap-Up settings](PRD.md#111-gap-up-momentum-scan-filters)
  are strategy defaults; general scan profiles can set their own thresholds.
- **Run history.** Persist each run's selected criteria and sources, market cutoff, candidate
  measurements with provenance and timestamps, outcomes and source failures. Mark delayed,
  stale, partial and missing data; an unavailable required measurement cannot pass. Keep past
  runs readable after profile or watchlist edits. Distinguish a successful scan with no
  matches from a failed scan.
- **Integration.** Keep IBKR-specific translation in the broker adapter and expose read-only
  market-data inputs to `scanner`. Keep candidate merging, filter evaluation and profile
  validation in `scanner`, with local scan state in SQLite. Reuse the existing connection,
  instrument qualification, calendar and clock. The browser uses public APIs and the existing
  localhost Host and origin checks.

## 3. Tasks

### M4-T1 — Watchlist and filter service

- **PRD:** [§15 Market scanners](PRD.md#15-market-scanners), [§11.1 Gap-Up filters](PRD.md#111-gap-up-momentum-scan-filters).
- **Branch:** `Fresh/feature/M4-T1-watchlist-and-filters`.
- **Scope:** Start with a read-only paper check for a representative US stock and ETF.
  Verify access to scanner parameters, current versus delayed quotes, prior close, daily
  volumes and pre-market trade bars. Record entitlements, pacing and coverage before choosing
  request budgets and freshness windows. Implement qualified watchlist identity, exclusions,
  profile validation and filter evaluation. Bound data requests and cache inputs according to
  their freshness needs.
- **Done when:** Watchlist evaluation reports matched, rejected and unavailable candidates
  using timestamped fixtures and the paper data available. Any missing strategy inputs are
  recorded for M5.
- **Tests:** Listing identity and type, filter boundaries, prior close across a holiday,
  stale/delayed or crossed quotes, insufficient history, and zero versus unknown volume.
- **User documentation:** Document data definitions and prerequisites in
  `docs/user/market-scans.md`.
- **Verification:** A read-only TWS paper probe retrieved the scanner catalog, qualified
  `AAPL` (NASDAQ) and `SPY` (ARCA), and retrieved prior closes and 20-session average daily
  volumes. A separate historical probe found all 330 pre-market minutes for both listings
  on 2026-12-18. IBKR returned error `10089` for live quotes on both listings: the connection
  lacks the required API market-data subscriptions. The scan marked price, gap and spread
  unavailable. Verify fresh live quotes with the appropriate entitlements during an active
  session before M5 relies on them.

### M4-T2 — Scans page, saved profiles and run history

- **PRD:** [§4 Architecture and interface](PRD.md#4-architecture-and-interface), [§15 Market scanners](PRD.md#15-market-scanners).
- **Branch:** `Fresh/feature/M4-T2-browser-and-history`. **Depends on:** M4-T1.
- **Scope:** Expose watchlist and profile editing, on-demand runs and run history through the
  public API and a **Scans** page. Let users try criteria once or save them as a profile.
  Show run status, market cutoff, measurements, source failures and outcome reasons. Bound
  concurrent runs and persist each run's completed results together. Read saved runs without
  making fresh market-data requests.
- **Done when:** A user can run a watchlist profile and reopen the same results after editing
  it and restarting with TWS closed.
- **Tests:** Validation and allowed origins, overlapping runs, partial failure, and history
  persistence across profile and watchlist edits and restart.
- **User documentation:** Add the browser workflow and history to `docs/user/market-scans.md`.
- **Verification:** In Chrome, saved a watchlist and profile, ran `AAPL` and `SPY` through
  TWS paper, and saw why live-quote filters were unavailable. After restarting in simulated
  mode with the same scan database, the saved run URL reopened the same results. API tests
  checked partial results and confirmed that editing a profile and watchlist does not change
  an existing run.

### M4-T3 — IBKR catalog, favorites and combined scans

- **PRD:** [§15 Market scanners](PRD.md#15-market-scanners).
- **Branch:** `Fresh/feature/M4-T3-ibkr-catalog-and-favorites`. **Depends on:** M4-T2.
- **Scope:** Retrieve the full catalog with `reqScannerParametersAsync` and run selected scans
  with `reqScannerDataAsync` in the `ib_async` adapter. Normalize codes, labels and supported
  instrument/location choices. Let the browser search by name or code, persist favorites, and
  save the chosen scan and optional watchlist in a profile. Explain local scope restrictions
  separately from broker rejections. Bound subscriptions and market-data requests within IBKR
  limits, release subscriptions on failure or disconnect, and keep successful results from
  one source when the other source fails.
- **Done when:** A user can find and favorite an advertised scan, configure it within the
  app's US stock/ETF scope, and run it alone or with a watchlist. A contract from both sources
  appears once and shows both sources.
- **Tests:** Catalog parsing and unavailable entries, favorites after restart, IBKR filter
  mapping, rank and result limits, timeout and disconnect cleanup, and cross-source merging.
- **User documentation:** Explain the catalog, favorites, profiles and IBKR result limits.

### M4-T4 — Scheduled scans, opening snapshot and acceptance

- **PRD:** [§14 Session management](PRD.md#14-session-management), [§15 Market scanners](PRD.md#15-market-scanners), [§11.4 Trade approval](PRD.md#114-trade-approval).
- **Branch:** `Fresh/feature/M4-T4-scheduled-scans`. **Depends on:** M4-T3.
- **Scope:** Let users opt in per profile. Use the exchange calendar and backend clock for
  a configurable pre-market cadence and a final snapshot at regular open (normally 09:30 ET).
  Persist scheduled run identity to prevent duplicates after restarts. Use observations
  available by the cutoff for the opening snapshot. Record missed or incomplete runs
  without treating later observations as opening data. Make the saved opening run discoverable
  by profile and trading date, and readable by run ID for M5.
- **Done when:** An opted-in profile produces a saved opening run with cutoff, criteria,
  measurements and data-quality status. Proposal generation at 09:35 ET belongs to M5.
- **Tests:** Holidays and daylight-saving boundaries, restart around open, overlapping runs,
  missed cutoffs, partial feeds and observations after the cutoff.
- **User documentation:** Document scheduling, the opening snapshot and missed runs.

## 4. Milestone acceptance

1. With IBKR paper and Read-Only API enabled, compare the catalog and a supported scan with
   TWS. Verify qualified stock and ETF candidates and one listing returned by both sources.
2. Favorite a scan, save a profile and verify both survive restart. Check the run's match,
   reject and unavailable explanations, then reopen the run with IBKR disconnected.
3. Verify the pre-market schedule and opening snapshot with a controlled clock and in a
   read-only paper session. Record which inputs are usable for M5, especially pre-market
   volume and bid/ask spread, which the M3 regular-hours archive cannot supply.
4. Run the regression suite and verify scan actions create no proposals and submit no orders.

Implement one task per branch and apply version bumps in merge order per
[project practices](practices.md) and [PRD §18.1](PRD.md#181-version-numbers).
