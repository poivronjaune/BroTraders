# Trade journal and notes

The journal saves eligible paper trade proposals, recorded broker activity,
and plain-text notes. Saving a proposal does not approve it or
send an order to IBKR. [Paper approval](paper-trading.md#approve-a-paper-bracket)
is an explicit next action.

## Use the browser

- Open **Journal** from the navigation. It opens the connected paper account
  automatically; while IBKR is disconnected, enter the paper account ID and
  select **Open journal**. The backend must still be running to read stored history.
- Select a trade to see the reviewed terms, approval state, broker order events,
  fills, commissions, and notes. Trailing-stop events show the trail and the
  trigger last reported by IBKR. An unapproved proposal shows an explicit
  approval panel. If the backend reports an unconfirmed submission, review the
  message and the TWS order list before taking further action.
- Under **Notes**, enter plain text and select **Save note**. Keep the trade URL
  to return to the same record after a restart or in a second tab.
- **Back to trade list** shows app proposals separately from unmatched TWS orders
  and fills. Older recorded activity is available using **Older activity**.

The sections below show the corresponding API commands.

## Save a proposal

Start the backend and connect to your paper account. During the regular US
session, prepare `$body` as in [Preview a long bracket](paper-trading.md#preview-a-long-bracket).
Use the same contract ID and prices. Include `quantity` if you want to review a
specific whole-share size. The backend reruns the preview before saving.

```powershell
$base = 'http://127.0.0.1:8000'
$headers = @{ Origin = 'http://127.0.0.1:8080' }
$proposal = Invoke-RestMethod "$base/api/trades/proposals" -Method Post `
    -Headers $headers -ContentType 'application/json' -Body $body
$accountId = $proposal.account_id
$proposalId = $proposal.proposal_id
```

An ineligible proposal is refused with the preview's block reasons. A saved
proposal captures the reviewed terms, estimate, warnings, and risk settings.
It does not reserve buying power. Use your configured web origin if you changed
it from the default.

## Read activity and add a note

```powershell
Invoke-RestMethod "$base/api/journal/$accountId" | ConvertTo-Json -Depth 12
$tradeUrl = "$base/api/journal/$accountId/$proposalId"
Invoke-RestMethod $tradeUrl | ConvertTo-Json -Depth 12
Invoke-RestMethod "$tradeUrl/notes" -Method Post -Headers $headers `
    -ContentType 'application/json' -Body (@{ text = 'Why I planned this trade' } | ConvertTo-Json)
```

Keep `account_id` and `proposal_id` to find the trade after restarting the backend.
Once recorded, the journal and its notes are available when TWS is disconnected.
The API shows up to 100 items in each list by default; use `limit` and
`offset` query parameters to read older entries.

- **App proposals** show linked broker order events, fills, actual costs, and
  notes. **External activity** shows unmatched TWS orders and fills separately.
  The journal does not guess which app trade a manual TWS fill belongs to.
- **Pending commission** means IBKR has reported a fill but not its commission.
  Commissions are totaled by currency. Known net realized P&L uses IBKR's
  reported net result as recorded in the budget; commissions aren't deducted again.
  Check the pending and unconverted counts before treating these figures as complete.
- **Incomplete history** means there is an unresolved submission or IBKR
  reports more filled shares on a recorded order than the journal has execution
  records for. IBKR may return only recent fills after a restart. An order missing
  from a new snapshot does not prove it was cancelled. External order status is
  the last observed state, and `reconciled_at` tells you when the last account
  snapshot completed.
- **Stop coverage alerts** flag positions whose working stop quantities don't
  match their held shares. The alert does not modify any orders.

Once the daily loss limit is observed during the regular session, the backend
records a paper-account lockout for that New York trading date. P&L recovery or
a restart does not clear it. M2-T3 blocks new eligible previews and proposals
for that day.
During enabled paper verification, the backend also attempts targeted cancellation
of eligible unfilled entries. Check the journal and Account alerts for entries
that require attention in TWS.
