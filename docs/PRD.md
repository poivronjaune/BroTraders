# Product Requirements Document: Algorithmic Trading Platform

Status: working PRD. See [§17](#17-build-order-and-workflow) for delivery, outstanding
acceptance checks and the next milestones. See `interview.md` for the source answers.
Items marked "Proposed" are open for review.

## 1. Introduction

A new automated or semi-automated trading platform, written as Python scripts, running on a
local computer and connected to Interactive Brokers (IBKR). It must be very modular and easy
to maintain, with modules that can be tested and used on their own.

- Fresh start. Existing BroTraders code is borrowed from only if a snag is hit.
- General rule: everything that can reasonably be a setting is a parameter.

## 2. Operating mode

- Automation is designed to be selectable per strategy. The default session is semi-automated.
- The user is usually present during sessions.
- API orders on Canadian marketplaces are blocked by default, with an override for users not
  subject to the restriction (for example, non-Canadian residents).

Reference: [Canadian residents restricted from programmatically trading Canadian products](https://www.interactivebrokers.com/docs/web-api/v1/requirements-limitations/canadian-residents-restricted-from-programmatically-trading-canadian-products)

## 3. Markets and instruments

- Mainly stocks and ETFs.
- Design for US, Europe and Asia-Pacific. Build US first. Extended and overnight trading come later.

Reference: [Overnight trading session](https://www.interactivebrokers.com/support/faq/content/overnight-trading-session-455082053)

## 4. Architecture and interface

- FastAPI backend, totally independent of any front end. Backend services provide no
  front-end features.
- First front end: light web interface. No Streamlit. Most work happens in the backend.
- Front ends get all data, including replays, through backend APIs or data streams.
- Multiple front ends must be able to run in parallel.
- Possible deployment: IBKR and backend on a dedicated network machine, several browsers.
- Proposed: REST for commands and queries, WebSocket for live and replay streams. Network
  access requires authentication and encryption. A trade proposal can be approved only once.
- Until then the backend listens on this computer only. It accepts changes only from the
  configured web client origins, and refuses requests addressed to another host name.
- The API cannot change the Canadian block, its own port or the allowed origins. Those are set
  in the settings file.
- Proposed defaults: backend port 8000, web client on port 8080.
- The web client is a separate folder (`web/`) of plain files that uses the public API only. It
  is served by its own small program (`web/serve.py`), also on this computer only. It shows the
  version, the account mode and the warnings, and changes settings through the API. It never
  changes the settings the API refuses to change.

### 4.1 Modules

One repository and one backend program, with separate packages. Each has a clear interface and
its own tests, and can run on its own. Recorded and
simulated data arrive with M3.

| Module | Responsibility |
|---|---|
| `broker` | Broker interface, IBKR connection and orders; simulated broker is a follow-up |
| `data` | Live feeds, historical import, local storage, historical market-data replay |
| `calendar` | Sessions, holidays, real and simulated clock |
| `scanner` | Candidate sources, filters, saved scans |
| `strategy` | Definitions, entry and exit building blocks |
| `risk` | Position sizing, limits, Canadian block, warnings |
| `trading` | Approvals, order lifecycle, reconciliation |
| `portfolio` | Account view, virtual budget, currency, commissions |
| `journal` | Trade records, notes, performance |
| `backtest` | Strategy backtesting, slippage, reports |
| `api` | FastAPI REST and streams |
| `web` | Separate client using only the API |

- Every order goes through `risk`, with no way around it.
- Current tools: SQLite for orders, journal and local minute history; YAML for app settings;
  pytest for tests. Strategy parameter storage is planned for M5.
- The web interface is independent: it can be replaced, and other input tools can be added,
  all using the same public API.

### 4.2 MCP gateway for AI tools

- A client of the same public API, with no special route into trading logic.
- Level: read and research. AI tools can see positions, journal, scans and backtests, run
  backtests and save draft strategies for the user to review. Design to allow trade proposals
  later.
- Off by default. Separate credentials for AI agents, with permissions enforced by the backend.
- Every AI request is logged.
- No risk override and no risk limit changes through the MCP server. AI tools cannot approve
  trades.
- Proposed: build after the core platform.

## 5. IBKR connection and paper trading

- TWS API through TWS or IB Gateway, selected by configuration, using `ib_async` behind the
  platform's own broker interface.
- Paper trading is the default. Enabling live trading requires a deliberate step.
- The platform connects automatically when the backend starts and keeps retrying. The web
  interface can disconnect and connect.
- Until live trading is enabled, an account that is not a paper account is refused. A paper
  account is recognised by an identifier starting with `D`.
- The client ID (default 0) and the retry delay (default 10 seconds) are settings.
- Disconnecting on request stops the retries until the user connects again or restarts.

References: [Establishing an API connection](https://www.interactivebrokers.com/docs/tws-api/doc/connectivity/establishing-an-api-connection),
[TWS configuration for API use](https://www.interactivebrokers.com/docs/tws-api/doc/tws-settings/tws-configuration-for-api-use/introduction)

## 6. Offline development and simulation

- Goal: development, testing and simulation do not depend on an exchange being open. This
  arrives with the simulator in M3.
- Local setup, automated tests and M3 replay can run off-hours with TWS and IB Gateway closed.
- The IBKR account and order workflow requires TWS or IB Gateway. Broker-specific order
  behavior still needs supervised IBKR paper checks during a supported regular session.
- Keep the broker, market data and clock replaceable so later simulations can exercise the
  same application logic.

### 6.1 Simulator (milestone M3)

Implemented: local CSV import into canonical minute bars with deterministic duplicate handling
and import diagnostics; a browser coverage and gaps view; and one-series, one-session replay
with simulated time, play, pause, step, speed and restart. Simulated mode works offline and
keeps the IBKR paper order path disabled. See the [M3 plan](plan-M3.md) for verification and
the [simulator design](simulator.md) for follow-up account, order and fill simulation.

## 7. Account view, portfolio and journal

- One account. Amounts in CAD and USD.
- CAD/USD conversion rates both ways with projected amounts, as of the time of display.
  Proposed: show the time of each rate and use the last known rate when offline.
- Main screen: net liquidation value, cash, buying power, open positions, working orders,
  today's profit and loss, virtual budget used and available, risk per position (distance to
  stop), total open risk, daily loss limit status, commissions and net profit and loss.
- Performance page: trade history, equity curve, win rate, average win and loss, drawdown,
  results by strategy.
- Trading journal with notes, for learning from past trades.
- The account view updates live and shows the connection status and time of the last update.
- Proposed: record all performance data from the first version.

## 8. Risk management

All values are configurable and recorded in the journal.

| Setting | Default |
|---|---|
| Virtual budget (resettable) | 5000 USD |
| Risk per trade (loss if stop is hit) | 1% ($50) |
| Daily loss limit | 3% ($150) |
| Maximum open positions | 3 |
| Maximum in one position | 40% ($2,000) |

- The virtual budget is kept by the platform for paper trading and can be reset.
- Everything in the paper account counts against it, including positions and orders entered
  by hand.
- It follows results, after commissions, until reset. A manual adjustment corrects for fills
  the platform missed.
- Budget = starting amount + net realized results since the last reset + manual adjustments.
  Used = cost of open positions + value of unfilled entry orders. Available = budget minus
  used, with a warning when negative.
- Other currencies are converted to USD with IBKR's rates, a result once when recorded.
- A reset keeps open positions counted as used. Closing a position opened before the
  platform first ran still counts.
- On screen, the risk of a position is the distance to its working stop times the shares. A
  position without a stop is flagged and its whole value counts as at risk.
- A value above these limits is accepted with a warning. The limits are fixed for now.
- Every settings change is kept in a history with time, old value and new value. A change made
  by editing the file is recorded at the next start.
- A warning is given at every start while the Canadian block is off.

| Warn when | Limit |
|---|---|
| Risk per trade is above | 2% |
| Daily loss limit is above | 6% |
| Maximum open positions is more than | 5 |
| Maximum in one position is more than | 50% |

- When the daily loss limit is hit: block new entries for the rest of the day, cancel unfilled
  entry orders, keep protective stops, do not sell automatically.
- Proposed: store the risk settings on each trade.

## 9. Commissions

- Commission plans and rates are configurable, per market. Default plan: Fixed.
- Estimate commissions before approval and in backtests.
- Record IBKR's actual commission after each fill and show net profit and loss.
- Show net reward-to-risk on each trade proposal and warn when estimated costs exceed a
  configurable share of the risk (default 10%).

US stock rates as read on 2026-12-04, up to 300,000 shares a month. Rates can change.

| Plan | Per share | Minimum per order | Maximum per order | Other fees |
|---|---|---|---|---|
| Fixed | USD 0.005 | USD 1.00 | 1% of trade value | Regulatory |
| Tiered | USD 0.0035 | USD 0.35 | 1% of trade value | Regulatory, exchange, clearing |

IBKR states that an order persisting overnight counts as a new order for order minimums.

References: [IBKR Canada stock commissions](https://www.interactivebrokers.ca/en/pricing/commissions-stocks.php),
[Commission and fees report (API)](https://www.interactivebrokers.com/docs/tws-api/doc/order-management/commission-and-fees-report)

## 10. Trade management

### 10.1 Direction

- Design supports long and short. Only long trades are allowed by default and implemented first.

### 10.2 Exit templates

Interchangeable, chosen per strategy. R is the amount risked.

- Fixed bracket: entry, stop-loss and profit target (for example 2R).
- Trailing stop: the stop follows the price in the favourable direction, with no fixed target.
- Both are in the first version.

### 10.3 Protective stops held at IBKR

**What it is.** The exit order is sent to IBKR together with the entry, instead of the Python
program watching the price and sending an exit later. The working order is then meant to stay
active if the program, TWS or the computer stops.

**Bracket order.** A parent entry order with two child orders on the opposite side:

- a limit order to take profit;
- a stop order to limit the loss.

Children are linked to the parent by `parentId`. The group is sent with `transmit = False` on
all but the last order, so no part can fill before the whole bracket is in place. For a short
trade the sides are reversed.

**Trailing stop.** An IBKR trailing stop order takes either a fixed amount (`auxPrice`) or a
percentage (`trailingPercent`), not both.

**Requirements.**

- Every entry has a protective stop at IBKR whenever the session allows it.
- Proposed: protective orders of positions held beyond one day use good-till-cancelled (GTC);
  a DAY order expires.
- Proposed: on start-up and reconnection, compare IBKR positions and open orders with platform
  records, and alert on any position without a working stop.
- Proposed: handle partial fills so that stop quantity always matches the position.

**Limits.**

- A stop is not a guaranteed price. A price gap can fill far beyond it.
- A stop-limit order controls the price but may not fill at all.
- Standard stop orders on US stocks work during regular hours (09:30 to 16:00 ET). Overnight
  accepts limit orders only. Session management must define protection outside regular hours.
- GTC orders can be cancelled by IBKR in some cases, such as a stock split.

**To verify in paper testing.** Orders stay working after TWS disconnects; one child cancels
the other; behaviour on partial fills; behaviour in each session.

**References.**

- https://www.interactivebrokers.com/docs/general/order-types/complex-orders/bracket-orders
- https://www.interactivebrokers.com/docs/tws-api/ref/order
- https://www.interactivebrokers.co.uk/support/faq/content/order-types-times-force-allowed-377201135

## 11. Trading strategies

- First strategy: gap-up momentum.
- The backend owns strategy definitions and signal logic. The browser exposes only the
  parameters the backend declares editable, with validation messages and warnings from the API.
- Save validated parameter revisions separately from the strategy code. Pin each session to a
  definition version and parameter revision so edits do not change an already reviewed proposal
  or an active session. Record both versions and the originating scan in the journal.
- When to close a position is a strategy parameter.
- Keep reusable boundaries for candidate selection, entry signals and exits. Strategy evaluation
  consumes timestamped inputs and emits a proposal or a reason to skip. Risk, approval and
  broker execution stay in their existing modules. Use the same evaluation in paper and offline
  validation; add new building blocks as strategies need them.
- Proposed close options: end of day at a set time, hold overnight, or after a number of days.

### 11.1 Gap-up momentum: scan filters

Default values to be tested, not proven settings. All are strategy parameters.

| Filter | Default | Proposed warning when |
|---|---|---|
| Share price | USD 3 to 50 | minimum below USD 3 |
| Minimum gap | 4% | below 2% or 10% and above |
| Average daily volume | 500,000 or more | below 500,000 |
| Pre-market volume | 100,000 or more | below 100,000 |
| Maximum spread | 0.5% | above 0.5% |

- Every range is a parameter the user can change, with a clear warning when a value is too
  aggressive. This applies to configurable ranges generally.
- Proposed: warning thresholds are configurable too, and the journal records any warning
  that was active when a trade was made.
- Proposed: stocks only, no ETFs, for this strategy.

### 11.2 Gap-up momentum: entry

All values are strategy parameters.

- Trigger: opening range breakout. Buy when price breaks the high of the opening range.
- Opening range: first 5 minutes by default; choice of 1, 5, 15 or 30.
- Initial stop: below the opening range low.
- No new entries after 11:00 ET.
- One attempt per stock per day.
- Maximum entry price above the trigger, to avoid chasing a spike. Proposed default: 0.5%
  above the trigger, using a stop-limit entry order.
- Position size follows the risk per trade and the maximum position size (section 8).

### 11.3 Gap-up momentum: exit

All values are strategy parameters.

- Default: bracket with a profit target at 2R and the stop below the opening range low.
- Close any open position at 15:55 ET if neither has filled.
- A trailing stop must be selectable eventually for this strategy (see the exit templates in
  section 10.2).
- Proposed: follow the exchange calendar, so early-close days move the closing time.
- Proposed: place the timed exit at IBKR where possible, so closing does not depend on the
  program running. To verify in paper testing.

### 11.4 Trade approval

- First version: approve in advance. After the opening range forms (09:35 ET with the
  default range), the user reviews each proposal and approves it. The platform places the
  entry order and its bracket at IBKR, and it fills only if price breaks out.
- Design so the approval method can be selectable per strategy.
- Unfilled entry orders are cancelled automatically at 11:00 ET.
- Armed orders count toward the open position and risk limits.
- Each proposal shows entry, stop, target, shares, estimated costs, net reward-to-risk and
  warnings.

## 12. Slippage and backtesting

Slippage is the difference between the expected price and the actual fill price. It is an
important concern for this platform, in particular for gap-up momentum.

Example: 100 shares with a USD 50 risk. USD 0.05 of slippage on both entry and exit costs
USD 10, or 20% of the risk, before commissions.

### 12.1 Proposed requirements

- Slippage model is configurable and replaceable, at three levels:
  1. fixed amount per share or percentage;
  2. based on the bid/ask spread, with a limit on the share of bar volume that can fill;
  3. replay of historical bid/ask ticks.
- Conservative fill rules: if stop and target fall in the same bar, assume the stop filled
  first; a gap through a stop fills at the available price, not the stop price; a limit order
  fills only if price trades through it.
- Report every backtest at several slippage levels (none, 1x, 2x, 3x).
- Record expected price, order time, fill price and fill time for each order, and use these to
  calibrate the model.
- Include estimated slippage in net reward-to-risk and in the cost warning.

### 12.2 Data and testing limits

- IBKR provides no historical data for securities that no longer trade. Backtests on IBKR data
  alone have survivorship bias. A second data source may be needed.
- Bars of 30 seconds or less older than six months are not available.
- Historical bid/ask ticks: last 3 years, up to 1,000 per request, market data subscription
  required.
- Historical requests are rate limited (for example 60 requests in 10 minutes for small bars;
  bid/ask requests count twice). Data must be downloaded once and stored locally.
- Paper fills are simulated from the top of the book, and stops are always simulated. Paper
  results do not prove live slippage.

References: [Paper account limitations](https://www.interactivebrokers.com/support/faq/content/limitations-paper-trading-account-35807733),
[Historical data limitations](https://interactivebrokers.github.io/tws-api/historical_limitations.html),
[Historical time and sales](https://www.interactivebrokers.com/docs/tws-api/doc/md/historical-ticks)

### 12.3 Backtesting

All values are parameters.

- Build in this order: single run with a report; visual replay of a day on a chart, showing
  each signal and fill; validation, with comparison of saved runs and a held-back period that
  is not used for tuning.
- Backtest, replay and paper trading use the same strategy code.
- Readiness checklist before a strategy goes to paper trading, and later live. It warns and
  does not block.

| Check | Starting value |
|---|---|
| Trades tested | at least 100 |
| Profit factor (total gains / total losses), after commissions and 1x slippage | at least 1.3 |
| Result at 2x slippage | not losing |
| Maximum drawdown | no more than 15% |

## 13. Historical data

- Start with the project's own raw minute data and what IBKR provides. Buy good quality data
  later; budget to be decided when it becomes a blocking requirement.
- Every source plugs into the same data interface. Proposed: store data locally so replays and
  backtests work offline.

### 13.1 Own minute data (optional, low quality)

- Location: https://github.com/MapleFrogStudio, one repository per month, named like
  `DATA-2026-10`. Covers a few years for some stocks.
- A filename date is the collection date, for data of an earlier day. A month's repository can
  therefore hold data from the previous month's last day.
- Configurable local folder where data is saved or downloaded.
- Retrieval directly from the GitHub repositories, if possible.
- The data is raw: it may have missing dates, duplicates and other defects.

Observed in `DATA-2026-10` only (checked 2026-12-04; other months not checked):

- 463 CSV files named `<exchange><part>-YYYY-MM-DD.csv`, about 2.8 GB with Git history.
- Columns: Datetime, Ticker, Adj Close, Close, High, Low, Open, Volume. `Adj Close` is empty.
- NASDAQ, NYSE, AMEX, TSX and TSX Venue groups; 5,455 distinct tickers.
- 23 trading days, 2026-09-30 to 2026-10-30.
- Regular hours only (09:30 to 15:59). **No pre-market or after-hours data.**
- A median ticker file entry has bars for about 41% of the 390 session minutes.
- Data date is 1 to 4 days before the filename date, so some days appear in several files.

Proposed requirements:

- Take the data date from the `Datetime` column, not the filename.
- Import step: remove duplicates (with a stated rule when copies differ), convert to a compact
  local format, and report missing days and gaps.
- Do not invent missing bars.
- Label every backtest with its data source and quality. On this data, the pre-market volume
  filter cannot be tested.

### 13.2 IBKR data

Subject to the limits in section 12.2.

### 13.3 Purchased data (later)

Needed for delisted securities and better quality.

## 14. Session management

- Version 1 trades regular hours only (09:30 to 16:00 ET). It scans pre-market and during
  regular hours.
- Design for pre-market, after-hours and overnight trading.
- Proposed: each session is a configuration profile with its hours, allowed order types and
  risk limits, driven by the exchange calendar.

Reference: [Order types allowed overnight](https://www.interactivebrokers.co.uk/support/faq/content/order-types-times-force-allowed-377201135)

## 15. Market scanners

- Two candidate sources, selectable and combinable: a user watchlist and the IBKR scanner.
  The same backend filters apply to both. The scanner supports qualified US-listed stocks and
  ETFs, with instrument type selectable independently of any strategy.
- Load the IBKR scan catalog from the connected TWS or IB Gateway. The browser shows what
  IBKR advertises and lets the user search by name or code. Mark combinations outside the
  app's US stock and ETF scope as unavailable, and report broker restrictions on supported
  combinations when IBKR rejects a request.
- Let the user favorite individual scan types and save named profiles with their instrument,
  location and filter settings. Show favorites and saved profiles separately from the symbol
  watchlist, which contains instruments rather than scans.
- Refresh the scan during pre-market, with a final list at 09:30 ET and proposals at 09:35 ET.
- Save each run with its criteria, market as-of time, sources, candidate measurements and
  pass/fail or unavailable reasons. Saved results are available offline.
- Apply the user's exclusion list. For the initial US scope, exclude unsupported and
  unqualified listings. De-duplicate by qualified contract identity rather than ticker.
- IBKR limits: at most 50 results per scan code and 10 API scans active at once. Scanner
  results carry no market data, so prices and volumes are requested separately.

Reference: [TWS API market scanners](https://interactivebrokers.github.io/tws-api/market_scanners.html)

## 16. Future features (not in the first version)

| Feature | Requirement |
|---|---|
| Short selling | Designed for from the start; disabled by default |
| Bracket then trail | Fixed stop first, trailing after the trade reaches +1R |
| Scale out | Sell part at a target and trail the rest |
| Unattended operation | Once the app is stable |
| Alerts | Phone or other method to call the user back to the session |
| Full automation | Selectable per strategy, subject to applicable rules |
| Europe and Asia-Pacific | Added after the US |
| Desktop app | Uses the same backend |
| Command-line front end | Uses the same backend |
| Trailing stop for gap-up momentum | Selectable instead of the 2R bracket |
| Other approval methods | Approve at the breakout, or approve a watchlist once |
| Pre-market high breakout trigger | Selectable entry building block |
| Pullback to VWAP trigger | Selectable entry building block |
| Pre-market and after-hours trading | Own order types and wider-spread protection |
| Overnight trading | Limit orders only; stop protection needs its own design |
| Full-market scan | Evaluate every stock using a paid data provider |
| Automatic parameter optimisation | Later, with care, since it can easily fit noise |
| AI trade proposals through MCP | AI submits proposals; the user approves in their own interface |
| Multiple strategies | Several saved strategy definitions in use |
| Strategy selection by market conditions | Idea not yet defined; to be defined together later |

## 17. Build order and workflow

Goal: a minimal trading app quickly, then build the rest iteratively.

| Milestone | Delivered or planned scope | Status |
|---|---|---|
| [M0 Foundation](plan-M0.md) | Python packaging and tests, validated settings and change history, logging, localhost API, browser Setup and broker interface | Complete and accepted |
| [M1 Portfolio](plan-M1.md) | IBKR paper connection and reconnect controls, streamed account view, positions and working orders, CAD/USD rates, virtual budget and risk display | Complete and accepted |
| [M2 Paper trading](plan-M2.md) | Manual long US stock and ETF entry, risk and commission preview, once-only approval, fixed brackets and [broker-held trailing stops](plan-M2-trailing-stop.md), daily-loss enforcement, reconciliation, journal and notes | Implemented; supervised IBKR order acceptance pending |
| [M3 Simulator](plan-M3.md) | Local minute-bar import and diagnostics, coverage and gaps, simulated clock and offline browser replay | Implemented and exercised in Chrome; milestone acceptance pending review |
| [M4 Market scans](plan-M4.md) | Read-only stock and ETF discovery, editable scan profiles, browser results and saved runs | Next |
| [M5 Gap-Up Momentum](#172-m5-gap-up-momentum) | Backend-owned, browser-tunable opening-range strategy; offline signal validation followed by supervised paper approval | Planned after M4 |
| Later | Simulated orders and fills, backtest reports and validation, performance analytics and other expansion | Planned |

**Manual paper trading today.** In the browser, go to **Account → Trade**, choose a qualified
US listing, enter a buy limit and either a fixed stop and target or a trailing stop, then
review and save the proposal. Open the proposal in **Journal** and explicitly approve its
terms. Approval can send the linked orders during a US regular session with a fresh,
reconciled IBKR paper account and current session P&L. The file-only
`account.paper_order_verification` setting is off by default, and IBKR's Read-Only API
must be off for supervised submission. See the [paper trading guide](user/paper-trading.md).
The browser approval workflow has been exercised against an isolated broker fixture; see
the [remaining IBKR checks](plan-M2.md#5-acceptance-on-ibkr-paper) and [trailing-stop checks](plan-M2-trailing-stop.md#acceptance).

Start with M4: the scanner provides useful results on its own and verifies the data needed by
M5. Run the remaining M2 broker checks in parallel; they gate M5 paper execution, while scans
and offline signal work can proceed. M3 replay can validate signal timing on suitable inputs;
it cannot validate fills or P&L. Live trading stays disabled until backtesting exists.

### 17.1 M4 Market scans

See the [M4 plan](plan-M4.md) for tasks and acceptance. Build the watchlist and common
filter service first, then the Scans page and saved runs, the full IBKR catalog and favorites,
and scheduled opening snapshots for M5. Scan actions never create proposals or send orders.

### 17.2 M5 Gap-Up Momentum

1. **M5-T1 — Backend definition and browser parameters** ([§11 Trading strategies](#11-trading-strategies)).
   Define the opening-range strategy and its parameter schema in the backend. Let the browser
   edit and save scan criteria, range length, entry cap and cutoff, and fixed-bracket and timed
   exit settings. Use the proposed stocks-only default for the first release, pending a decision
   on ETFs. Preserve manual proposals and their existing journal records.
2. **M5-T2 — Offline signal and proposal review** ([§11.2 Entry](#112-gap-up-momentum-entry),
   [§11.4 Approval](#114-trade-approval), [§13 Historical data](#13-historical-data)).
   Evaluate the saved opening scan and completed opening-range bars using the session clock;
   emit one reviewable proposal per eligible candidate, with provenance and skip reasons.
   Test incomplete opening ranges, early closes, cutoff boundaries, restarts and no lookahead.
   Use timestamped test fixtures or captured scan inputs for pre-market volume and spreads:
   the current regular-hours minute archive cannot supply those measurements. Offline proposals
   cannot be sent to a broker.
3. **M5-T3 — Supervised strategy orders** ([§8 Risk](#8-risk-management),
   [§11.3 Exit](#113-gap-up-momentum-exit), [§11.4 Approval](#114-trade-approval)).
   Extend the existing order path to support a stop-limit breakout entry with an attached
   fixed bracket. Size from the entry cap, recheck risk at approval, enforce one attempt per
   listing per session, and cancel unfilled entry quantity at the cutoff. Implement a
   calendar-aware timed exit that coordinates with working protection. Require M2 acceptance
   for the bracket path and verify stop-limit, partial-fill, cutoff and timed-exit behavior on
   IBKR paper before releasing M5 order submission.

M5 first delivers inspectable, reproducible signals. Paper execution requires explicit
approval of each proposal. Trailing exits for Gap-Up remain a follow-up.

### 17.3 Branches

- `NewStart` is the stable version. The user manages merges into it.
- Every change is made on its own clearly named branch, formatted
  `Fresh/<category>/<branch-name>`. `Fresh` is constant; category is for example `docs` or
  `feature`.
- A branch for a milestone task includes the milestone and task ID:
  `Fresh/<category>/<milestone>-<task>-<short-name>`, for example
  `Fresh/feature/M0-T1-project-structure`.
- `main` is not used in the short term.

## 18. Project practices and documentation

- Documentation is part of coding and project practice, not an afterthought.
- A user guide in `docs/user/` lets a new user learn how to use the solution. It is updated
  with each feature.
- Plans link every task to its milestone and to the feature documented in this PRD.
- The project is BroTraders, the web interface shows "Bro Traders", and the Python package is
  `brotools`. Python 3.13, `pip` and `venv`.
- Details and the definition of done are in `practices.md`.

### 18.1 Version numbers

- Format `major.minor.build`, starting at `0.0.1`. No further parts.
- Each merged milestone task increases only the build number.
- The version is defined once, in `pyproject.toml`, and shown by the API and web interface.
- A number is given in merge order.
- Minor increases when a whole milestone is accepted (M0 accepted gives `0.1.0`), with build
  back to 0. Major becomes 1 when live trading is first released (`1.0.0`).

## 19. Still to define

- Paid data provider and budget (when it becomes blocking).
- Testing approach in detail.
- When the MCP gateway is built.
- Whether gap-up momentum includes ETFs.
- Which European and Asia-Pacific exchanges.
