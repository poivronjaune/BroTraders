# Market scans

M4-T1 provides a read-only watchlist scan from the command line. Browser scan profiles and
history, the IBKR scan picker and favorites, and scheduled scans are later M4 tasks.

## Run a watchlist scan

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
