# Plan: M1 Portfolio

Status: draft for review (2026-12-06). Items marked "Proposed" were suggested by Claude and are
not yet confirmed. Tasks are built and tested one at a time.

## 1. Outcome

With TWS or IB Gateway logged in to your paper account, the backend connects by itself, and the
browser shows the account and the virtual budget, updating live.

M1 sends no orders: the order operations of the broker interface are refused until M2.

Not in M1: order entry, enforcement of risk limits, journal and notes (M2); performance page
(needs the journal); simulator (M3).

## 2. Decisions

| # | Topic | Decision |
|---|---|---|
| D1 | What counts against the virtual budget | Everything in the paper account, including positions and orders entered by hand |
| D2 | Results | The budget follows results, after commissions, until reset. A manual adjustment corrects for missed fills |
| D3 | Screen updates | Live, over a WebSocket, with connection status and time of last update |
| D4 | Connection | Automatic at backend start, retried until it succeeds. Connect and Disconnect buttons on the web page |
| D5 | Account type | Anything other than a paper account is refused |

## 3. Proposed rules

Please confirm or change these before the task that uses them.

### 3.1 Virtual budget (M1-T3)

- Budget = starting amount + net realized results since the last reset + manual adjustments.
- Used = cost of open positions + value of unfilled entry orders. Price swings of open
  positions do not change it.
- Available = budget minus used. A negative value is shown with a warning.
- Amounts in other currencies are converted to USD with IBKR's rates. A result is converted
  once, at the rate when it is recorded.
- A reset starts again from the amount in the settings. Open positions stay and still count
  as used.
- Closing a position that was opened before the platform first ran still counts.
- Each reset and adjustment is kept with its time, amount and a note.
- Fills and budget entries are stored in SQLite, in a local folder that Git ignores. A fill is
  never counted twice.

### 3.2 Risk shown on screen (M1-T3)

- Risk of a position = distance from the current price to its working stop, times the shares.
- A position without a stop is flagged, and its whole value counts as at risk.
- Daily loss limit status compares IBKR's profit and loss of the day, in USD, with the limit
  (3% of the budget by default). It is information only until M2.

### 3.3 Connection (M1-T1)

- New settings: client ID (default 0) and retry delay (default 10 seconds).
- The backend starts and stays usable when TWS or IB Gateway is not running.
- Disconnect stops the retries until you click Connect or restart the backend.
- A paper account is recognised by an account ID starting with `D`, in addition to the refusal
  of the live ports.

## 4. To verify on IBKR paper

These affect the design and cannot be checked without your TWS.

- Client ID 0 reports orders entered by hand in TWS, as they happen.
- Which data is still available when "Read-Only API" is enabled in TWS.
- IBKR's per-position profit and loss updates fast enough for live prices. Ordinary account
  updates can be several minutes apart.
- IBKR's realized result on a closing fill already includes commissions.
- How far back fills are returned after the platform was off.
- Reconnection after the daily restart of TWS or IB Gateway.

## 5. Testing

No broker test stand-ins (PRD 6). Automated tests cover conversions, budget and risk
calculations, storage, and the API while disconnected. Behaviour against IBKR is checked by
you, with a short checklist in each task.

## 6. Tasks

### M1-T1 IBKR connection

- **PRD:** 5 IBKR connection
- **Branch:** `Fresh/feature/M1-T1-connection`
- **Depends on:** M0 accepted
- **Scope:** connect, disconnect, status, retries and paper check, using `ib_async` behind the
  broker interface. A command to test the connection.
- **Done when:** the command connects to your paper account, and reports clearly when TWS is
  closed or the account is not paper.
- **Tests:** settings, retry logic and account type check.
- **User documentation:** `docs/user/connect.md` (TWS and IB Gateway setup).

### M1-T2 Account data

- **PRD:** 5; 7 Account view
- **Branch:** `Fresh/feature/M1-T2-account-data`
- **Depends on:** M1-T1
- **Scope:** account summary, balances and rates, positions, open orders, fills, commissions
  and events. The command prints them.
- **Done when:** the values match what TWS shows, including a trade entered by hand.
- **Tests:** conversion of IBKR values to the platform's types.
- **User documentation:** `docs/user/connect.md`.

### M1-T3 Portfolio and virtual budget

- **PRD:** 7; 8 Risk management (virtual budget); 9 Commissions
- **Branch:** `Fresh/feature/M1-T3-portfolio`
- **Depends on:** M1-T2
- **Scope:** rules 3.1 and 3.2, currency conversion, commissions and net result, storage.
- **Done when:** a trade entered by hand and closed changes the budget as expected, and the
  budget is the same after a restart.
- **Tests:** budget, reset, adjustment, repeated fills, currency and risk calculations.
- **User documentation:** `docs/user/budget.md`.

### M1-T4 API and live stream

- **PRD:** 4 Architecture and interface
- **Branch:** `Fresh/feature/M1-T4-account-api`
- **Depends on:** M1-T3
- **Scope:** connect at start; endpoints for status, connect, disconnect, account, reset and
  adjustment; WebSocket stream. The stream checks the web origin, like the other requests.
- **Done when:** the data is available with no web client, and foreign origins are refused.
- **Tests:** endpoints while disconnected, validation, origin checks.
- **User documentation:** `docs/user/start.md`.

### M1-T5 Account page

- **PRD:** 4; 7 (main screen)
- **Branch:** `Fresh/feature/M1-T5-account-page`
- **Depends on:** M1-T4
- **Scope:** the main screen of PRD 7, live, with Connect and Disconnect, budget reset and
  adjustment, and a link to the setup page. Stale data is clearly marked.
- **Done when:** a change made in TWS appears on the page without reloading it.
- **Tests:** web server and requests the page sends; manual checklist in `web/README.md`.
- **User documentation:** `docs/user/account-page.md`.

## 7. Versions and merging

Tasks go in order, and you merge each into `NewStart` before the next starts. Versions follow
PRD 18.1: M1-T1 is `0.1.1`, and an accepted M1 gives `0.2.0`.
