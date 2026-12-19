# Plan: M2 Paper trading

Status: implemented through M2-T5 (`0.2.5`). Supervised IBKR paper acceptance is pending.

## 1. Outcome

From the browser, find a stock or ETF, enter a trade, review its size, costs and risk,
and explicitly approve it once. Bro Traders sends the entry, stop-loss and profit target
to IBKR paper as one bracket. The journal automatically records the proposal, order
activity, fills and commissions; the user can add a note and find it after a restart.

M2 starts from the [M1 account view and virtual budget](plan-M1.md). It covers manual,
long-only US stocks and ETFs during regular sessions. Live trading stays disabled.
Scans, strategy signals, strategy-specific cutoffs and timed exits, performance charts,
and the M3 simulator are outside this milestone.

## 2. Working defaults for review

| Topic | Proposed M2 default |
|---|---|
| Entry | Whole shares, buy limit, DAY, regular hours only. A limit gives sizing a known worst entry price. No add-on to a symbol with an existing position or pending entry in M2. |
| Exits | Fixed bracket: sell stop-market and sell limit target. Use GTC exits so a held position does not lose its stop at the close, subject to paper verification. Stops work only in eligible sessions and do not guarantee a fill price. |
| Trailing stop | Pending. Implement the five tasks below with fixed brackets. Revisit trailing-stop planning once all five are implemented. |
| Trade sizing | Suggest the maximum whole-share size allowed by current limits; allow a smaller size. Use loss to the stop plus estimated entry and stop-exit commissions for sizing. Report estimated net reward-to-risk after the applicable entry and exit costs. Label any fees excluded from the estimate; actual commissions come from IBKR. |
| Journal | Group app trades by proposal; put unmatched TWS activity in a clearly labeled external-activity view. External activity still counts for account-wide risk. Allow a timestamped plain-text note on an app trade, including after it closes. |

## 3. Rules that apply across tasks

- **One order path.** FastAPI and the web client never send orders directly to IBKR.
  Only `trading` can request a broker mutation, and `risk` must authorize it. M2 exposes
  no standalone entry, arbitrary order-edit, or manual-close API. Keep the current
  localhost, Host and allowed-Origin checks on all new routes.
- **Preview vs. approval.** A preview never sends an order. Distinguish hard blocks
  from warnings such as high estimated costs or settings above the advisory thresholds.
  On approval, recheck the qualified instrument, account, current settings and exposure,
  and session. If the approved terms or warnings changed, require another review rather
  than changing the order silently. Refuse approval while the paper account is disconnected,
  stale, unreconciled, or missing inputs needed to enforce a limit.
- **Account-wide exposure.** Reuse M1's budget and risk inputs. Count TWS positions,
  remaining entry quantities and app submissions awaiting broker confirmation. Count one
  slot per instrument with a position or armed entry, and include existing and reserved
  exposure in checks. Do not count a bracket's mutually exclusive exits twice as entry
  exposure. Keep USD conversions consistent with M1 and treat unknown exposure as unknown.
- **Daily loss.** Use M1's IBKR daily P&L in USD and the configured daily limit. On a
  breach, persist an account-scoped lockout for the rest of the US trading day, even
  if P&L recovers, settings change, or the backend restarts. Block new entries; cancel
  remaining entry quantities where IBKR permits targeted cancellation. Never globally
  cancel all orders, remove protection on filled shares, or liquidate a position.
  Verify which TWS-entered orders this client can cancel. Surface any that need action
  in TWS and retain the lockout. Confirm IBKR's P&L reset boundary before using new-day
  data to allow trading again.
- **Once-only submission.** Serialize approvals that share the paper account so that
  two tabs cannot spend the same budget. Transactionally claim the proposal and persist
  its risk snapshot, entry reservation and unique leg references before broker I/O.
  Duplicate approvals return the recorded state. A timeout or lost acknowledgement
  leaves the submission uncertain and reserved until reconciled; never blindly resend it.
- **Protection and recovery.** Reconcile positions, orders and executions on startup
  and reconnect, matching app references and durable broker IDs. Do not treat an absent
  order as proof of cancellation or resubmit on that basis. Alert visibly on an
  unresolved submission or missing/mismatched stop coverage. Verify that partial entry
  fills are protected and that cancellation of the remainder preserves the stop on
  filled shares. Block release of the order path until this is demonstrated on paper.

## 4. Tasks

### M2-T1 Qualified instruments and sessions

- **PRD:** [§2 Canadian block](PRD.md#2-operating-mode), [§3 instruments](PRD.md#3-markets-and-instruments), [§5 paper connection](PRD.md#5-ibkr-connection-and-paper-trading), [§14 sessions](PRD.md#14-session-management).
- **Branch:** `Fresh/feature/M2-T1-instruments-and-sessions`
- **Depends on:** M1 accepted.
- **Scope:** Implement broker instrument lookup and qualification behind the existing
  `Broker` interface. Preserve the contract ID and authoritative listing identity;
  distinguish the listing from the routing exchange and never infer it from currency
  or ticker alone. Use the existing `Clock` and a regular-session schedule with holidays,
  early closes and US daylight-saving rules. Keep broker writes disabled.
- **Done when:** A person can select an unambiguous US listing, and unknown or
  unsupported listings and closed sessions produce clear reasons the backend can use.
- **Tests:** Instrument conversion and ambiguous listings, session boundaries,
  holidays and early closes; confirm contract details against IBKR paper.
- **User documentation:** `docs/user/connect.md` for contract lookup prerequisites and
  `docs/user/paper-trading.md` for supported instruments and hours.

### M2-T2 Risk preview and sizing

- **PRD:** [§8 risk](PRD.md#8-risk-management), [§9 commissions](PRD.md#9-commissions), [§10 trade management](PRD.md#10-trade-management), [§11.4 proposal details](PRD.md#114-trade-approval).
- **Branch:** `Fresh/feature/M2-T2-risk-preview`
- **Depends on:** M2-T1.
- **Scope:** Validate entry, stop and target prices, price increments, and whole-share
  quantity. Enforce paper-only, long-only, US listing and the file-controlled Canadian
  block; disabling the Canadian block does not expand M2 market support. Apply the virtual
  budget, buying power, risk per trade, maximum position size, open-position count and
  daily loss checks. Reuse the M1 exposure logic, extending it where needed for linked
  exits, armed orders and partial fills. Return executable terms, suggested size, USD
  exposure, estimated commissions, net reward-to-risk, warnings and hard-block reasons
  through the preview API. No order placement.
- **Done when:** The preview gives repeatable sizing and explains any block, including
  existing exposure from TWS, unavailable inputs and an exhausted daily limit.
- **Tests:** Decimal rounding, fee minimums/caps, warning threshold, exact limit
  boundaries, multiple exit legs, partial fills, same-symbol exposure, stale and
  unknown data, and preview API validation.
- **User documentation:** `docs/user/paper-trading.md` and `docs/user/budget.md`.

### M2-T3 Durable approvals, journal and reconciliation

- **PRD:** [§4 API and storage](PRD.md#4-architecture-and-interface), [§7 journal](PRD.md#7-account-view-portfolio-and-journal), [§8 risk records](PRD.md#8-risk-management), [§9 actual commissions](PRD.md#9-commissions), [§10.3 reconciliation](PRD.md#103-protective-stops-held-at-ibkr).
- **Branch:** `Fresh/feature/M2-T3-trade-journal`
- **Depends on:** M2-T2.
- **Scope:** Persist proposals, approval claims, reservations, risk settings and
  warnings, broker references, order events and notes in SQLite under the local data
  directory. Reuse M1's execution and commission ingestion, including corrected fills.
  Link fills and late commission reports to journal trades without double-counting net
  results. Keep pending costs and incomplete history visible. Add journal list, detail
  and note APIs. Implement restart reconciliation and the daily-loss latch in storage
  before enabling any submit route.
- **Done when:** Concurrent claims cannot both win, retries of recorded broker events
  are idempotent, notes survive restart, and existing M1 budget history is preserved.
- **Tests:** SQLite migration from M1, concurrent claims, out-of-order events and late
  commissions, restart recovery, account isolation, and journal route validation
  including forbidden origins.
- **User documentation:** `docs/user/journal.md` for activity, notes and explanations
  of pending costs and incomplete broker history.

### M2-T4 Paper bracket submission and daily-loss enforcement

- **PRD:** [§5 paper trading](PRD.md#5-ibkr-connection-and-paper-trading), [§8 daily-loss action](PRD.md#8-risk-management), [§10.3 broker-held stops](PRD.md#103-protective-stops-held-at-ibkr), [§17 M2](PRD.md#17-build-order-and-workflow).
- **Branch:** `Fresh/feature/M2-T4-paper-brackets`
- **Depends on:** M2-T3.
- **Scope:** Qualify and verify the paper account at approval and submission. Submit
  the linked parent and children with `parentId`, releasing transmission only on the
  final leg. Map broker acknowledgement, rejection, partial fill and cancel states and
  handle interrupted staging without sending a second bracket. Reconcile before
  permitting more submissions after reconnect. Wire the loss latch to targeted
  cancellation and alert when cancellation or stop coverage cannot be confirmed.
- **Done when:** One approval sends exactly one fully linked paper bracket; invalid
  approvals send nothing. The stop stays working after disconnect, one exit cancels its
  sibling, partial fills are protected, and daily-loss enforcement leaves that
  protection in place. Confirm these on IBKR paper before accepting the task.
- **Tests:** Request mapping, lifecycle and rejection transitions, refresh vs. approval,
  duplicate submission protection, daily lockout across restart and trading-day rollover;
  the paper checklist below covers broker behavior.
- **User documentation:** `docs/user/connect.md` for turning off TWS Read-Only API on
  paper and `docs/user/paper-trading.md` for approval, protective orders and recovery.

### M2-T5 Browser workflow and milestone acceptance

- **PRD:** [§4 browser client](PRD.md#4-architecture-and-interface), [§7 journal](PRD.md#7-account-view-portfolio-and-journal), [§11.4 proposal details](PRD.md#114-trade-approval), [§17 M2](PRD.md#17-build-order-and-workflow).
- **Branch:** `Fresh/feature/M2-T5-paper-trading-page`
- **Depends on:** M2-T4.
- **Scope:** Add trade entry, review and explicit approval screens; show order and
  protection status, lockouts and stale data. Add journal history, trade detail and
  notes in the existing plain web client using only public APIs. Link the pages from
  the account screen and reuse the account stream for live account and risk status.
- **Done when:** A user completes the full paper trade from the browser, two tabs see
  the same result, and the journal shows both the broker activity and the saved note
  after restart.
- **Tests:** API requests and error states from the browser, plus the end-to-end paper
  checklist below.
- **User documentation:** `docs/user/paper-trading.md`, `docs/user/journal.md` and
  the links from `docs/user/README.md`.

## 5. Acceptance on IBKR paper

### Verification recorded for M2-T5

Chrome was tested against the public API and a temporary SQLite database with an
isolated broker fixture. The browser blocked an off-increment preview, saved a
valid proposal without sending it, and recorded one bracket submission for two
tab approvals. It displayed a partial fill, late commission, stop coverage and
daily-loss lockout. The saved note and the lockout were visible after restarting
the backend. This verifies the browser and local persistence, not IBKR order
behavior. A separate read-only check against IBKR paper in Chrome displayed both
SHOP listings, blocked the Canadian listing and refused the US preview after
regular hours. No orders were sent to IBKR in either check.

### Remaining supervised checks

Run during a supported US regular session with TWS or IB Gateway connected to paper.
Use automated tests for calculations, persistence, API behavior while disconnected
and broker data conversion; use IBKR paper for order behavior, as in PRD §6.

1. Preview a valid US trade and examples that must block. Confirm previews and blocked
   approvals place nothing. Change risk or exposure between preview and approval and
   verify the browser asks for a new review or reports a block.
2. Approve the same proposal from two tabs. In TWS, confirm exactly one parent, one
   stop and one target with the reviewed prices and quantities. Confirm the unfilled
   entry reserves budget and a slot without reserving its exits.
3. Confirm fill and exit reporting, sibling cancellation, and broker-held protection
   across disconnect and reconnect. Check partial fills and cancellation of the
   remaining entry against the actual working stop quantity. A scenario that has
   not been observed on paper is not yet verified.
4. Trigger the loss limit in the paper account using a small test threshold. Confirm
   new entries are blocked, cancellable entries are pulled, protection remains,
   any TWS orders requiring manual cancellation are identified, and restarting does
   not clear the day's lockout. Restore the previous setting after the check.
5. Verify a delayed commission updates the correct journal trade without duplicating
   the fill or budget result. Add a note and confirm it survives a restart.

The broker checks should also establish how to distinguish rejected, completed and
unknown submissions after reconnect, and whether GTC exits stay in force across the
session boundary. Update the plan or PRD if paper results require a scope decision.

**M2-T5 closeout reminder:** Once all five M2 tasks are implemented, remind the user
to plan trailing-stop orders as a follow-up.

## 6. Versions and merging

The user reviews and merges each task into `NewStart` before the next starts. Follow
[project practices](practices.md) and [PRD §18.1](PRD.md#181-version-numbers). With
M1 accepted, M2 tasks increment the build from `0.2.1` through `0.2.5` in merge
order. M2 acceptance gives `0.3.0`.
