# Product Requirements Document: Algorithmic Trading Platform

Status: draft, requirements interview in progress. See `interview.md` for the source answers.
Items marked "Proposed" were suggested by Claude and are not yet confirmed.

## 1. Introduction

A new automated or semi-automated trading platform, written as Python scripts, running on a
local computer and connected to Interactive Brokers (IBKR). It must be very modular and easy
to maintain, with modules that can be tested and used on their own.

- Fresh start. Existing BroTraders code is borrowed from only if a snag is hit.

## 2. Operating mode

- Automation is designed to be selectable per strategy. The default session is semi-automated.
- The user is usually present during sessions.
- API orders on Canadian marketplaces are blocked by default, with an override for users not
  subject to the restriction (for example, non-Canadian residents).

Reference: [Canadian residents restricted from programmatically trading Canadian products](https://www.interactivebrokers.com/docs/web-api/v1/requirements-limitations/canadian-residents-restricted-from-programmatically-trading-canadian-products)

## 3. Markets and instruments

- Mainly stocks and ETFs.
- Design for US, Europe and Asia-Pacific. Build US first, including extended and overnight hours.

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
- Proposed: show net reward-to-risk on each trade proposal and warn when estimated costs
  exceed a configurable share of the risk (default 10%).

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

## 11. Future features (not in the first version)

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

## 12. Still to define

- Trading strategies.
- Data acquisition, historical data and market scanners.
- Session management (regular, pre-market, after hours, overnight).
- Backtesting.
- Module structure and testing.
- Price range and liquidity preference.
- Which European and Asia-Pacific exchanges.
