# Simulated broker: design and development plan

Status: proposed, for review. See PRD sections 6, 12 and 17.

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
| Price source | Scripted or replayed prices, supplied from outside |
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

## 6. Development by milestone

Each milestone has a simulator work package, separate from the platform work and on its own
branch.

| Package | Simulator work | Done when |
|---|---|---|
| S0 (with M0) | Interface, account ledger, reset, clock, contract tests | An account can be created, read and reset in tests |
| S1 (with M1) | Positions, orders list, profit and loss, CAD and USD, saved state, scripted example account | The portfolio page works with no TWS |
| S2 (with M2) | Fill engine, brackets, trailing stop, costs, fault injector, scripted price scenarios | Entry, stop, target, partial fill, rejection and disconnection tests pass |
| S3 (with M3) | Sample and saved scan results | The scan page works offline |
| S4 (with M4) | Replay of a historical day with speed, pause and step | A recorded day runs from proposal to journal |

S3 supplies scanner data. Proposed: it sits behind the data and scanner interfaces and is not
part of the broker.

## 7. Checking it against IBKR

- The same contract tests run against the simulator and, by hand, the IBKR paper account.
- Record observed differences. Where the simulator should match, add a test and fix it.

## 8. Safety

- Every screen shows clearly whether the broker is simulated, IBKR paper or live.
- Simulated trades are kept apart from paper and live trades in the journal.
