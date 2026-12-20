# Market scans

Run read-only watchlist scans from **Scans** in the browser or from the command line. The
IBKR scan picker, favorites and scheduled scans are later M4 tasks.

## Use the browser

1. Start the [backend and web client](start.md) and open **Account → Scans**.
2. Enter one symbol per line in **Symbols**. If the scan reports an ambiguous listing,
   use `SYMBOL,contract ID` to select one of the listed contracts. **Save watchlist** stores
   these symbols as a reusable list; **Load watchlist** copies it into the current form.
3. Set the instrument type and filters. A blank limit is off. To run the current criteria
   once, select **Run scan**. To reuse them, enter a name and select **Save profile**.
   Choose that profile from the picker to edit it, or choose **New profile** and enter a
   different name to save a copy. Each profile saves the symbols currently in the form.
4. Review the match, rejection or unavailable reason for each listing and the measurements
   behind it. The results show the criteria used, with timestamps displayed in Eastern time.
   Market-data requests are paced, so scans that need history may take several minutes.
5. Return to **Scan history** to open a run, including after restarting the backend or
   disconnecting IBKR. Closing the browser doesn't stop the run. Profile and watchlist edits
   do not change saved results. Fresh runs require a paper connection; simulated mode can
   open saved results but cannot start a fresh run.

The browser keeps saved profiles, the reusable watchlist and runs in `DATA/scans.db`.

## Run a watchlist scan from the command line

Connect to [IBKR paper TWS or Gateway](connect.md). Read-Only API can stay enabled. Use an API
client ID that isn't already in use (for example, stop the backend first if both use the same
settings). Activate the project's Python environment.

Save a JSON profile, for example `watchlist.json`:

```json
{
  "watchlist": [{"symbol": "AAPL"}, {"symbol": "SPY"}],
  "min_price": "3",
  "max_spread_pct": "0.5"
}
```

```powershell
python -m brotools.scanner watchlist.json
python -m brotools.scanner --check-catalog watchlist.json
```

The second command also checks that IBKR can return its scanner catalog. Scan results are
printed as JSON. Each candidate is marked `matched`, `rejected` or `unavailable`, with
measurements and any reasons. Exit code `2` indicates that at least one candidate could not
be evaluated or the catalog check failed. Exit code `1` indicates a setup or connection error.

A profile accepts up to 50 watchlist entries. If a symbol has multiple eligible listings,
select the exact listing by adding `"broker_id": "..."` to its watchlist entry. Set
`"instrument_kind"` to `"stock"` or `"etf"`, or omit it to allow both. Use
`"excluded_symbols"` or `"excluded_contracts"` to leave particular instruments out.

## What the filters measure

| Filter | Measurement |
|---|---|
| `min_price`, `max_price` | USD midpoint of a fresh live bid and ask |
| `max_spread_pct` | Bid/ask difference as a percentage of midpoint |
| `min_gap_pct` | Midpoint change in percent from the previous US regular-session close, using IBKR daily trade bars |
| `min_average_daily_volume` | Mean reported trade volume over `average_daily_sessions` prior regular sessions (default 20) |
| `min_premarket_volume` | Reported trade volume in completed one-minute bars from 04:00 ET to the scan time or regular open, whichever is earlier |

Omit a filter to leave it disabled. The scanner only requests historical inputs needed by
enabled filters. Large watchlists with history filters take longer because requests are paced.
The quote timestamp is the local receipt time; `max_quote_age_seconds` sets the maximum age
for either side (default 15). Delayed, frozen, unconfirmed or unusable quotes cannot pass a
required quote filter. Market-data permissions depend on your IBKR subscriptions.

Pre-market volume is unavailable when the feed does not cover every expected minute. For a
thinly traded symbol, IBKR may omit minutes with no trades, so a sparse response cannot
establish the total. The scanner distinguishes a reported zero from a missing minute.
