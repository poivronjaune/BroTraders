# Simulated broker: design and development plan

Status: proposed design. The [M3 plan](plan-M3.md) covers data import, quality,
simulated time and replay. The trading simulator described here follows that
foundation. See PRD sections 6, 12, 13 and 17.

## 1. Purpose

Develop, test and demonstrate the platform without TWS or an open market. It is a simple
simulation behind the platform's own broker interface. It does not imitate the IBKR API, and
its results do not prove how real orders behave.

## 2. Parts

| Part | Job |
|---|---|
| Broker interface | The operations both the simulator and the IBKR adapter provide |
| Account ledger | Cash by currency, positions, average cost, profit and loss |
| Order book | Orders and their states, parent and child links |
| Fill engine | Decides if, when and at what price an order fills |
| Cost models | Commission and slippage, shared with the rest of the platform |
| Clock | Real or simulated time, supplied from outside |
| Price source | Replayed or scripted prices, supplied from outside |
| Data import | Loads downloaded data, manages duplicates, logs errors |
| Quality analysis | Shows where the raw data is bad |
| Fault injector | Forces partial fills, rejections, delays and disconnections |
| State store | Saves, loads and resets a session |

## 3. Interface (first sketch)

- Connection: connect, disconnect, status.
- Queries: account summary, positions, open orders, executions.
- Commands: place bracket, place trailing stop, modify, cancel.
- Events: order status, fill, commission, connection change.

Strategy, risk and web code never know which broker is behind the interface.

## 4. Fill rules

All are parameters. Defaults are pessimistic, for one-minute bars.

- An order cannot fill on data from before it was placed.
- Market order: next bar's open, plus slippage.
- Limit order: fills only if price trades through the limit.
- Stop order: triggers when price reaches the stop; fills at the stop, or at the open if the
  price gapped past it, plus slippage.
- Stop-limit entry: triggers at the stop and fills no worse than the limit, or stays unfilled.
- If stop and target are both reachable in one bar, the stop fills first.
- If entry and stop are both reachable in one bar, assume the stop was hit.
- Filled quantity is limited to a share of the bar's volume.
- When one exit fills, the other is cancelled or reduced to match the position.
- The same inputs and random seed give the same results.

## 5. Simplifications in the first version

- Long positions only. The design allows short positions later.
- Cash account behaviour: no margin.
- Regular hours only.
- No order book depth or queue position.

## 6. Data import and quality

- Source: the configured local folder or, if possible, the GitHub data repositories
  (PRD section 13.1). Original files are never changed.
- Take the data date from the `Datetime` column, not the filename.
- Duplicate management: identify rows by source exchange group, ticker and time.
  Identical copies are merged. For copies that differ, the M3 plan proposes keeping
  the one from the latest collection date, with a stable tie-break, and logging both.
- Error log, kept for analysis: file, ticker, time, problem and action taken. Problems include
  unreadable files, duplicates, conflicting copies, missing days, gaps and invalid values.
- Quality view: coverage by day, ticker and exchange; missing days and minutes; duplicate and
  conflict counts.
- Missing bars are reported, never invented.

## 7. Simulated time and replay

- A simulated clock drives replays of downloaded data, with speed, pause and step.
- Replays work with the market closed and without TWS.

## 8. Development sequence

| Step | Work | Done when |
|---|---|---|
| M3-T1 | Data import, duplicate management, error log | A month imports, and reimport leaves bars and issue totals unchanged |
| M3-T2 | Data quality analysis and view | Bad raw data is visible by day, ticker and exchange |
| M3-T3 | Simulated clock and replay service | A downloaded day replays deterministically with pause, step and speed |
| M3-T4 | Browser replay and offline startup | A user can inspect and replay a day with TWS and IB Gateway closed |
| Follow-up | Account ledger, orders, fill engine, brackets, trailing stop, costs, failures | Order scenarios pass their tests |

Each step has its own branch. Scripted price paths are used in tests of the fill rules.

## 9. Checking it against IBKR

- The same contract tests run against the simulator and, by hand, the IBKR paper account.
- Use what was learned from paper trading in M2 to set the simulator's behaviour.
- Record observed differences. Where the simulator should match, add a test and fix it.

## 10. Safety

- Every screen shows clearly whether the broker is simulated, IBKR paper or live.
- Simulated trades are kept apart from paper and live trades in the journal.
