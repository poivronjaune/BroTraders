# Product Requirements Document: Algorithmic Trading Platform

Status: draft, requirements interview in progress. See `interview.md` for the source answers.
Items marked "Proposed" were suggested by Claude and are not yet confirmed.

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

### 4.1 Modules

One repository and one backend program, with separate packages. Each has a clear interface and
its own tests, and can run on its own with fake or recorded data.

| Module | Responsibility |
|---|---|
| `broker` | IBKR connection, orders, simulated broker |
| `data` | Live feeds, historical import, local storage |
| `calendar` | Sessions, holidays, real and simulated clock |
| `scanner` | Candidate sources, filters, saved scans |
| `strategy` | Definitions, entry and exit building blocks |
| `risk` | Position sizing, limits, Canadian block, warnings |
| `trading` | Approvals, order lifecycle, reconciliation |
| `portfolio` | Account view, virtual budget, currency, commissions |
| `journal` | Trade records, notes, performance |
| `backtest` | Replay, slippage, reports |
| `api` | FastAPI REST and streams |
| `web` | Separate client using only the API |

- Every order goes through `risk`, with no way around it.
- Tools: SQLite for orders and journal, Parquet for price history, YAML for strategies and
  settings, pytest for tests.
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

References: [Establishing an API connection](https://www.interactivebrokers.com/docs/tws-api/doc/connectivity/establishing-an-api-connection),
[TWS configuration for API use](https://www.interactivebrokers.com/docs/tws-api/doc/tws-settings/tws-configuration-for-api-use/introduction)

## 6. Offline development and simulation

- Development, testing and simulation must not depend on an exchange being open.
- Proposed: replaceable broker, market data and clock interfaces, with a simulated broker and
  replay of historical data.

### 6.1 Simulated broker (proposed design)

- The platform defines its own broker interface. Two implementations: an IBKR adapter using
  `ib_async`, and a simulated broker. Configuration selects one.
- It does not replicate the IBKR API or protocol, and needs no TWS.
- It keeps cash, positions and orders, fills orders from replayed or sample prices on the
  platform clock, applies commission and slippage models, and handles parent and child orders.
- It can be told to produce partial fills, rejections and disconnections for tests.
- State can be reset to a chosen starting point.
- Shared tests check that both implementations behave the same where they should.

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
- Definitions are simple, interactive if possible, need minimal coding, and can be saved.
- When to close a position is a strategy parameter.
- Proposed: a definition is a validated, versioned file (for example YAML) edited through a
  form in the web interface. Signal logic lives in tested Python building blocks that the
  definition selects and configures. The journal records the definition version of each trade.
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

- Two candidate sources, selectable and combinable: the IBKR scanner and a user watchlist.
  The same strategy filters apply to both.
- Refresh the scan during pre-market, with a final list at 09:30 ET and proposals at 09:35 ET.
- Save every scan result, to replay any morning offline and build a history.
- Exclusion lists: symbols never wanted, and Canadian-listed stocks in live API trading.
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

Requested order:

1. Foundation: project structure, Python tests, and a setup section that updates the
   configuration files.
2. Portfolio: account information and its web interface.
3. Scans.
4. A first strategy, without backtesting in the first version.
5. Journal entries.
6. Later work to be decided.

Milestones (reordered so that a paper trade can be placed early, and renumbered):

| Milestone | Delivers | Simulated broker |
|---|---|---|
| M0 Foundation | Structure, settings, tests, setup page | Broker interface and a basic account that can be reset |
| M1 Portfolio | Account view in the browser, simulated and IBKR paper | Cash, positions, orders, profit and loss |
| M2 Paper trading | Manual trade entry, risk checks, approval, bracket orders, journal and notes | Order filling, brackets, partial fills, rejections, commissions, slippage, sample prices |
| M3 Scans | IBKR scanner plus watchlist, filters, saved results | Sample and saved scan data |
| M4 Strategy | Gap-up proposals that use the M2 approval step | Replay of a trading day |

Proposed: trailing stop orders are delivered in M2 with brackets.

Simulator work is a separate package in each milestone (S0 to S4), described in
`simulator.md`.

Live trading stays disabled until backtesting exists. Trades are recorded in the journal
automatically from the first order.

Branches:

- `NewStart` is the stable version. The user manages merges into it.
- Every change is made on its own clearly named branch.
- `main` is not used in the short term.

## 18. Still to define

- Paid data provider and budget (when it becomes blocking).
- Testing approach in detail.
- When the MCP gateway is built.
- Whether gap-up momentum includes ETFs.
- Which European and Asia-Pacific exchanges.
