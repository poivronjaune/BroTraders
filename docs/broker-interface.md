# Broker interface (M0-T4)

Status: reviewed and accepted on 2026-12-05. Code: `src/brotools/broker/` and `src/brotools/calendar/clock.py`.

The rest of the platform talks to a broker only through this interface. The IBKR connection
(M1) and the simulator (M3) are two implementations of it. The IBKR one
(`src/brotools/broker/ibkr.py`) only connects so far (M1-T1): account data arrives in M1-T2
and orders in M2. The simulator does not exist yet.

## Operations

| Operation | What it does |
|---|---|
| `connect`, `disconnect`, `status` | Connection. Disconnecting does not cancel orders |
| `account_summary` | Net liquidation, cash, buying power, today's profit and loss, cash and rate per currency |
| `positions` | Open positions |
| `open_orders` | Every order that is not done, including ones placed by hand |
| `executions` | Recent fills and their commissions |
| `find_instruments` | Stocks and ETFs matching a symbol |
| `place_order` | One order, for example closing a position |
| `place_bracket` | Entry, protective stop and optional target together |
| `modify_order`, `cancel_order` | Change or cancel |
| `subscribe` | Events: connection, order, fill, commission |

Operations that talk to the broker are `async`.

## Data

| Type | Content |
|---|---|
| `Instrument` | Symbol, currency, kind (stock, ETF, other), listing exchange, broker's identifier |
| `AccountSummary` | Totals in the account's base currency |
| `Position` | Quantity (negative if short), average cost, price and profit when known |
| `OrderRequest` | An order the platform wants to place |
| `BracketRequest` | The parts of a bracket |
| `Order` | An order as the broker reports it |
| `Execution`, `Commission` | A fill, and its cost, which can arrive later |
| `ConnectionStatus` | State, and whether the account is paper, live, simulated or unknown |

## Rules enforced

- A bracket cannot be built without a protective stop.
- Bracket parts have the same instrument and quantity, exits on the opposite side, and prices
  on the correct side of each other.
- Orders from the platform are whole shares of stocks or ETFs. Reported positions and orders
  can be anything held in the account.
- Every requested order has its own `reference`, to match it after a restart.
- Money and prices are `Decimal`, and times have a time zone.

## Not enforced here

- Risk limits, long only and the Canadian block belong to the `risk` module (M2).
- `place_order` can send an entry without a stop. Only `trading` may call it, after `risk`.
- Duplicate references across separate requests are for `trading` to prevent.

## Not included yet

- Market data and quotes (the `data` module).
- Timed orders, such as the 15:55 close of the gap-up strategy. To add with that strategy,
  after checking the behaviour on IBKR paper.

## Clock

`Clock` has `now()` (UTC) and `sleep_until(moment)`. `RealClock` is the only one for now.
Exchange sessions and holidays are not part of this task.

## Review decisions (2026-12-05)

1. The account information is sufficient.
2. The order types are enough for now.
3. `place_order` keeps allowing orders without a stop. The requirement that every entry has a
   protective stop (PRD 10.3) is for the `risk` module to apply in M2.
