# Paper trading: instruments and regular sessions

M2-T1 lets you look up instruments and check market hours. It does not send orders.
The browser trade form comes later in M2.

## Find an instrument

Start [TWS or IB Gateway](connect.md) with your paper login, then
[start the backend](start.md). Leave **Read-Only API** enabled for this task.
In PowerShell, using the default backend address:

```powershell
Invoke-RestMethod 'http://127.0.0.1:8000/api/instruments?symbol=AAPL' |
    ConvertTo-Json -Depth 4
```

Use the exact symbol shown by TWS. For a symbol with a space, encode it as `%20`
in the URL. The response lists qualified contracts available through SMART, each with its `broker_id`
(IBKR contract ID), `exchange` (primary listing), currency and instrument kind.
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

## Verify on IBKR paper

1. Look up `AAPL` and `SPY`; compare their contract IDs and primary exchanges with
   TWS, and confirm that the latter is identified as an ETF.
2. Look up `SHOP` or another ticker cross-listed in the US and Canada. Compare
   the returned listings against TWS. Each returned contract has its own ID, and
   a Canadian listing returned by IBKR has a block reason.
3. Try a ticker that doesn't exist and confirm the result is empty. Disconnect
   from IBKR in the Account page and confirm lookup reports the disconnection
   while the regular-session endpoint still responds.
