# Plan: M2-T6 Paper trailing-stop orders

Follow-up to [M2 Paper trading](plan-M2.md). Branch:
`Fresh/feature/M2-T6-trailing-stop`. Depends on M2-T1 through M2-T5.

Status: implemented in `0.2.6`. Supervised order verification on IBKR paper remains pending.

**PRD:** [§8 risk](PRD.md#8-risk-management), [§9 commissions](PRD.md#9-commissions),
[§10 exit templates and protective stops](PRD.md#10-trade-management), and
[§17 build order](PRD.md#17-build-order-and-workflow).

1. **Preview and risk.** Keep fixed brackets as the default. For a trailing
   exit, require an explicit initial trigger and exactly one positive USD
   amount or percentage. The initial trigger must be below the buy limit and
   at least one configured trail away from that limit. Validate prices and
   dollar offsets against the IBKR price grid. Size using the initial trigger
   plus entry and stop commissions. Show no target or target-based reward.
2. **Approval, IBKR and reconciliation.** Reuse the paper-only approval,
   daily loss and once-only claim. Persist only two leg references. Stage the
   DAY buy limit and release it with the attached GTC IBKR sell `TRAIL`.
   Send the initial trigger as `trailStopPrice` and only one of `auxPrice` and
   `trailingPercent`. Reconcile without requiring a target. Use broker-reported
   order events for the current trigger, and keep the reservation if submission
   or stop coverage cannot be confirmed. No client-side trailing or stop edits.
3. **Browser and compatibility.** Add a trail option to Trade and display
   the exact trail settings in both review screens and the order history.
   Preserve existing fixed-bracket requests, saved proposals, and notes.

## Acceptance

- Automated: check both forms, invalid combinations and increments,
  commission-inclusive sizing, legacy records, exact two-leg mapping and
  reconciliation, and the browser flow.
- On IBKR paper: check both amount and percentage configurations during a US
  regular session. Verify one parent and one attached stop from two approvals,
  the initial trigger and upward ratchet, protection after partial fills and
  cancellation of the remainder, and persistence after disconnect and across
  sessions. Confirm that the daily-loss action leaves protection in place.
  Keep order submission behind the existing supervised paper verification
  opt-in until these behaviors are confirmed. These checks do not replace the
  pending core M2 broker acceptance checklist.

User guide: [Paper trading](user/paper-trading.md) and [Journal](user/journal.md).

Chrome exercised both trail previews and one two-leg percentage approval
against the local API and a temporary SQLite database with an isolated broker
fixture. A separate read-only IBKR paper check qualified both forms and blocked
the previews after regular hours. Neither check placed an IBKR order.
