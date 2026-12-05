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

## 3. Open questions

- Type of user interface.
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
