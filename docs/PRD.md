# Product Requirements Document: Algorithmic Trading Platform

Status: draft, requirements interview in progress

## 1. Introduction

A new automated or semi-automated trading platform, written as Python scripts,
running on a local computer and connected to Interactive Brokers. It must be very
modular and easy to maintain, with modules that can be tested and used on their own.

## 2. Decisions so far

- Fresh start, designed from the requirements sessions (see `interview.md`).
- Existing BroTraders code may be reviewed and borrowed from only if a snag is hit.
- Development starts with paper trading.
- Automation is designed to be selectable per strategy. The default session is semi-automated.
- The user is usually present. Unattended operation comes later, once the app is stable,
  possibly with phone or other alerts.
- API orders on Canadian marketplaces are blocked by default, with an override for users
  not subject to the restriction (for example, non-Canadian residents).
- Instruments: mainly stocks and ETFs, on multiple exchanges across time zones.
- Markets: design for US, Europe and Asia-Pacific. Build US first, including extended and
  overnight hours.
- Offline development: most development happens when markets are closed. Development,
  testing and simulation must not depend on an exchange being open. Proposed approach:
  replaceable broker, market data and clock interfaces, with a simulated broker and replay
  of historical data.
- IBKR connection: TWS API through TWS or IB Gateway, selected by configuration, using
  `ib_async` behind the platform's own broker interface.
- Paper trading is the default. Enabling live trading requires a deliberate step.
- The paper trading portfolio budget must be resettable. Proposed approach: a virtual budget
  kept by the platform, separate from the IBKR paper account balance.
- A user interface is required. The command line must not be the only input and control
  mechanism.
- Interface: web front end first. FastAPI backend, totally independent of any front end.
  No Streamlit. The front end stays light and most work happens in the backend.
- Front ends get all data, including replays, through backend APIs or data streams.
- Multiple front ends must be able to run in parallel. A desktop app may come later and use
  the same backend.
- Possible deployment: IBKR and the backend on a dedicated network machine, with several
  browsers connecting to it.
- Proposed approach: REST for commands and queries, WebSocket for live and replay streams.
  Network access requires authentication and encryption, and each trade proposal can be
  approved only once, whichever front end sends the approval.
- A command-line front end may also be developed later. Backend services must not provide
  front-end features.

### Account view

- One account only. Amounts in both CAD and USD.
- Show CAD to USD and USD to CAD conversion rates, with projected converted amounts. Rates
  taken at the time of display are sufficient; real-time rates are not required.
- Main screen: net liquidation value, cash, buying power, open positions, working orders,
  today's profit and loss, virtual budget used and available, risk per position (distance to
  stop), total open risk, daily loss limit status, commissions and net profit and loss.
- Separate performance page: trade history, equity curve, win rate, average win and loss,
  drawdown and results by strategy.
- Trading log with notes on trades, for learning from past trades.
- Proposed: record the data the performance page needs from the first version, and show the
  time of each exchange rate (last known rate when offline).

### Risk management

- Default risk per trade: 1% of the virtual budget (loss if the stop is hit), configurable.
- The trading journal records the risk setting in effect, since it may change between
  trading sessions. Proposed: store it on each trade as well.
- Virtual budget resets to 5000 by default; the amount is a user parameter. Currency: USD.
- Defaults, all configurable and recorded in the journal: daily loss limit 3% ($150 on the
  default budget), 3 open positions maximum, 40% ($2,000) maximum in one position.
- When the daily loss limit is hit: block new entries for the rest of the day, cancel unfilled
  entry orders, keep protective stops on open positions, and do not sell automatically.

## 3. Open questions

- Which European and Asia-Pacific exchanges come later.
- Price range and liquidity preference.

## 4. Sections to define

1. Vision and scope
2. IBKR integration and paper trading
3. Account view and portfolio management
4. Risk management
5. Trade management (bracket orders, trailing stops) and commissions
6. Trading strategies
7. Data acquisition (including historical data) and market scanners
8. Session management (pre-market, regular, after hours, 24-hour)
9. Backtesting
10. Architecture, interface and testing
