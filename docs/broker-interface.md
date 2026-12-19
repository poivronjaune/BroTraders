# Broker interface (M0-T4)

Status: reviewed and accepted on 2026-12-05. Code: `src/brotools/broker/` and `src/brotools/calendar/clock.py`.

The rest of the platform talks to a broker only through this interface. The IBKR
implementation (`src/brotools/broker/ibkr.py`) connects and reads account data (M1),
qualifies instruments (M2-T1), and looks up price increments (M2-T2).
M2-T4 adds fixed paper bracket submission and targeted cancellation for
supervised verification. M2-T6 adds attached trailing stops. The [M3 plan](plan-M3.md)
adds the simulated clock and historical replay; the
[simulated broker implementation](simulator.md) follows that work.

## Operations

| Operation | What it does |
|---|---|
| `connect`, `disconnect`, `status` | Connection. Disconnecting does not cancel orders |
| `account_summary` | Net liquidation, cash, buying power, today's profit and loss, cash and rate per currency |
| `positions` | Open positions |
| `open_orders` | Every order that is not done, including ones placed by hand |
| `completed_orders` | Explicit terminal orders the broker still reports |
| `executions` | Recent fills and their commissions |
| `find_instruments` | Qualified stocks and ETFs matching an exact symbol, with separate results for distinct contracts |
| `price_increments` | Price bands for the qualified contract and its intended SMART route |
| `place_bracket` | Entry with fixed exits or one trailing stop, tied to the reviewed paper account |
| `cancel_order` | Ask the broker to cancel a verified unfilled entry |
| `place_order`, `modify_order` | Interface operations that are disabled in the M2 IBKR adapter |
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
| `Order` | An order as the broker reports it, with a durable order ID when assigned |
| `Execution`, `Commission` | A fill, its link to the order when known, and its cost, which can arrive later |
| `ConnectionStatus` | State, and whether the account is paper, live, simulated or unknown |

## Rules enforced

- A bracket cannot be built without a protective stop.
- Bracket parts have the same instrument and quantity, exits on the opposite side, and prices
  on the correct side of each other.
- Orders from the platform are whole shares of stocks or ETFs. Reported positions and orders
  can be anything held in the account.
- Every requested order has its own `reference`, to match it after a restart.
- Money and prices are `Decimal`, and times have a time zone.
- In instrument lookup results, `Instrument.exchange` is the verified primary
  listing exchange, or empty if unknown. The routing exchange cannot establish
  the listing.
- Journal reconciliation (M2-T3) matches the platform's reference or a durable
  broker order ID within the account. An ID local to a connection is not
  reliable enough to link history after a restart.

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
`calendar.sessions` uses that clock to report the US regular session using the
NYSE schedule, including holidays and early closes.

## Review decisions (2026-12-05)

1. The account information is sufficient.
2. The order types are enough for now.
3. `place_order` keeps allowing orders without a stop. The requirement that every entry has a
   protective stop (PRD 10.3) is for the `risk` module to apply in M2.
