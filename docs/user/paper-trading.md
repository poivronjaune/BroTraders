# Paper trading

You can look up instruments, check market hours and preview a proposed trade.
The preview does not approve, save or send an order. To save a proposal and
add notes, see [Trade journal and notes](journal.md).
## Use the browser

1. Start the [backend and web client](start.md), sign in to IBKR paper, and
   confirm **Account** shows a current paper snapshot.
2. Open **Trade**. Enter the exact symbol, choose the intended US listing by
   exchange and contract ID, and enter the entry price and exit settings.
   Keep the fixed stop and target, or choose [Trailing stop](#use-a-trailing-stop).
   Leave **Shares** blank for the suggested size, or enter your own whole-share
   quantity.
3. Select **Review trade**. Fix any blocking errors and check the prices, size,
   estimated loss, net reward-to-risk and warnings. **Save reviewed proposal**
   keeps that size for the next review. **Open saved proposal in Journal** shows
   exactly what was stored. Neither action sends orders.
4. For a [supervised paper check](#approve-a-paper-bracket), open that journal
   proposal, read the final terms, check **I reviewed these exact paper bracket
   terms**, and select **Approve paper bracket**. Check the result in both
   Journal and TWS. Open the same proposal URL in a second tab to see the same
   approval and broker activity.

The browser shows regular-session hours in local time, labeled with the US
trading date. If the account goes stale, reconnect from **Account** and wait
for a current snapshot. The backend still rechecks the account at approval.

The remaining sections show the same operations through the API for testing.

## Use a trailing stop

On **Trade**, select **Trailing stop, no profit target**. Enter an initial sell
trigger and then choose a **USD amount** or **Percentage**. For example, with a
buy limit of `100.00` USD, enter an initial trigger of `98.00` and either a
`2.00` USD trail or a `2`% trail. The two settings are alternatives: a percent
trail changes its dollar distance as the price changes.

The initial trigger must be at least the selected trail distance below the
entry limit. Review uses the loss from the entry limit to the initial trigger,
plus estimated entry and stop commissions. There is no profit target or
target-based reward-to-risk estimate. A stop-market order can fill below its
trigger if the price gaps.

In the API preview and proposal requests, keep `entry_price` and `stop_price`,
set `"exit_type": "trailing"`, provide `"trail_amount": "2.00"` or
`"trail_percent": "2"`, and omit `target_price`. The saved proposal and
journal show the exact trail selected. Approval uses the same paper verification
flag as a fixed bracket.

IBKR holds and moves the sell trail; Bro Traders does not move it locally.
The [trailing paper checklist](../plan-M2-trailing-stop.md#acceptance) covers
both forms, including how IBKR handles partial fills and disconnects.

## Find an instrument

Start [TWS or IB Gateway](connect.md) with your paper login, then
[start the backend](start.md). Leave **Read-Only API** enabled while looking up
contracts and reviewing trades.
In PowerShell, using the default backend address:

```powershell
Invoke-RestMethod 'http://127.0.0.1:8000/api/instruments?symbol=AAPL' |
    ConvertTo-Json -Depth 4
```

Use the exact symbol shown by TWS. For a symbol with a space, encode it as `%20`
in the URL. The response lists qualified contracts available through SMART, each
with its `broker_id` (IBKR contract ID), `exchange` (primary listing), currency
and instrument kind.
For a ticker on more than one exchange, identify the intended listing by its
primary exchange and contract ID. `SMART` routing and USD denomination don't
establish where an instrument is listed.

`block_reason` explains why a listing is outside M2's scope, including an
unverified listing venue. A null reason means only that the listing passes the
instrument scope check. An empty list means IBKR's search returned no exact
stock or ETF match. If the lookup reports a verification error, check the
contract in TWS. If it reports that IBKR is disconnected, connect from the
[Account page](account-page.md) and try again.

M2 supports long-only US-listed stocks and ETFs on the supported primary
listing venues. Canadian listings are outside M2 regardless of the Canadian
block setting.

## Check the regular session

```powershell
Invoke-RestMethod 'http://127.0.0.1:8000/api/sessions/us'
```

The response uses the current New York `trading_date` and shows today's
scheduled opening and closing timestamps in UTC (usually 09:30–16:00 ET).
It uses the NYSE regular-session calendar, including holidays and early closes,
and is available when IBKR is disconnected. A null `block_reason` means the
scheduled regular session is open; the closing instant is already outside the
session. The schedule does not report unscheduled halts.

## Preview a long bracket

During a US regular session, pick a qualified contract ID from instrument lookup.
For example, with the default web client origin and backend port:

```powershell
$body = @{
    symbol = 'SHOP'
    broker_id = '195014116'
    entry_price = '100.00'
    stop_price = '99.00'
    target_price = '102.00'
} | ConvertTo-Json
Invoke-RestMethod 'http://127.0.0.1:8000/api/trades/preview' `
    -Method Post -Headers @{ Origin = 'http://127.0.0.1:8080' } `
    -ContentType 'application/json' -Body $body | ConvertTo-Json -Depth 6
```

Use the contract ID your IBKR lookup returns. Set the `Origin` header to one of
the web origins in your settings if you changed the default. Prices are in USD
and must follow IBKR's price increments; the stop must be below the entry and
the target above it. Omit `quantity` for suggested sizing, or add a whole
number such as `quantity = 5` to review a smaller size.

- `maximum_quantity` is the largest whole-share size permitted by the financial
  limits at review time. A zero means even one share does not fit. A null means
  the preview was blocked before sizing.
- `terms` describes the buy limit, stop-market and limit target if the preview
  passed. `block_reasons` explains a refusal; blocked previews have no terms.
- `estimate` shows entry value, commission for each leg, loss at the stop and
  reward at the target after the relevant commissions. Stop and target costs
  are alternatives. The estimate excludes regulatory fees and slippage or gaps,
  and excludes exchange and clearing fees on the tiered plan.
- `warnings` describes advisory settings or high estimated costs. The cost
  warning compares the more expensive round trip with gross stop risk.

Eligibility uses the current paper-account snapshot. An existing position or
armed entry in the same contract blocks another trade, including one entered
in TWS. A missing price, exchange rate or daily P&L needed for the checks blocks
sizing. See [Virtual budget and risk](budget.md) for how exposure is counted.

## Approve a paper bracket

The order path is off by default while the behavior in the [paper acceptance
checklist](../plan-M2.md#5-acceptance-on-ibkr-paper) is being verified. For a
supervised check only, edit `config/settings.yaml` and set
`account.paper_order_verification: true` (under the `account:` section).
Use TWS or IB Gateway logged in to **paper**, with Read-Only API unchecked.
Restore read-only mode and set the flag back to `false` when finished.

Save a proposal using the [journal guide](journal.md#save-a-proposal). Review
its prices, shares, costs and warnings. To approve those specific terms:

```powershell
$approveUrl = "$base/api/trades/proposals/$accountId/$proposalId/approve"
Invoke-RestMethod $approveUrl -Method Post -Headers $headers | ConvertTo-Json -Depth 12
```

The backend rechecks the paper account, regular hours, same-session IBKR P&L,
instrument and risk. If the terms, estimate or warnings have changed, review
and save a new proposal. Approving a proposal again returns the original
claim and does not submit another bracket. The response is a receipt, not
confirmation of a fill; look in TWS and the journal for broker updates.

The fixed bracket is a buy limit (DAY) with a sell stop-market and sell limit
target (both GTC). A trailing entry links the same buy limit to a GTC sell
trailing stop-market without a target. Only the final linked leg transmits the group. If the broker
does not confirm submission, see `submission_message` and the journal
reservation. Check TWS for all three legs, including any untransmitted legs.
Do not assume an absent order was cancelled or approve a replacement while
the first submission is unresolved.

Check stop quantity after each partial fill and after cancelling any unfilled
remainder in TWS. The backend alerts on missing or mismatched protection; it
does not automatically replace or resize a stop. Whether IBKR keeps the
attached exits active after partial fills, cancellation or reconnect must be
verified in paper testing before general use.

When a daily loss lockout is recorded, the enabled paper order path asks IBKR
to cancel verified, unfilled entries individually. It leaves stops and other
exits alone. If an entry is partially filled, is not controlled by this client,
or cancellation cannot be confirmed, check the account alerts and handle it
in TWS. An order can still fill before IBKR accepts a cancellation.

## Verify on IBKR paper

1. Look up `AAPL` and `SPY`; compare their contract IDs and primary exchanges with
   TWS, and confirm that the latter is identified as an ETF.
2. Look up `SHOP` or another ticker cross-listed in the US and Canada. Compare
   the returned listings against TWS. Each returned contract has its own ID, and
   a Canadian listing returned by IBKR has a block reason.
3. Try a ticker that doesn't exist and confirm the result is empty. Disconnect
   from IBKR in the Account page and confirm lookup reports the disconnection
   while the regular-session endpoint still responds.
4. With a fresh account snapshot in a regular session, preview a valid bracket
   and retry with an off-increment price or more shares than the suggested size.
   Check the block reasons and confirm no new orders appear in TWS.

Use the [M2 paper acceptance checklist](../plan-M2.md#5-acceptance-on-ibkr-paper)
for order submission, stops, fills and daily-loss enforcement.
