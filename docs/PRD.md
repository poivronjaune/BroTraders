# Product Requirements Document: Algorithmic Trading Platform

Status: draft, requirements interview in progress

## 1. Introduction

A new automated or semi-automated trading platform, written as Python scripts,
running on a local computer and connected to Interactive Brokers. It must be very
modular and easy to maintain, with modules that can be tested and used on their own.

## 2. Decisions so far

- Fresh start, designed from the requirements sessions.
- Existing BroTraders code may be reviewed and borrowed from only if a snag is hit.
- Development starts with paper trading.

## 3. Open question

- Level of automation: signals only, semi-automated, fully automated, or selectable
  per strategy. Also whether the user is at the computer while it trades.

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
