# Account page

The Account page is the Bro Traders home page. It shows your IBKR paper
account, virtual budget, and risk. Select **Setup** to change settings.

## Open it

Log in to [paper TWS or IB Gateway](connect.md). With `(.venv)` active, run
these commands in two PowerShell windows:

```powershell
backend
```

```powershell
frontend
```

Open <http://127.0.0.1:8080>. The backend connects to IBKR automatically.
**Disconnect** closes the broker connection and pauses retries; **Connect**
resumes them. The page does not send trading orders.

If the commands are missing, reinstall the editable package with
`python -m pip install --no-deps -e .` from the repository. You can also use
`python -m brotools.api` and `python web\serve.py` directly.

## Read the figures

- **Account summary:** net liquidation, cash, buying power and today's P&L in
  the broker's base currency.
- **Virtual budget:** budget, used and available amounts in USD, net realized
  P&L and commissions since reset. A negative available amount is flagged.
- **Risk:** total open risk and the daily loss limit. Positions without a usable
  stop are flagged in the positions table. If the broker hasn't provided a
  price or rate, the corresponding figures may be incomplete.
- **Currency balances:** native cash and conversions, including the CAD/USD
  rates in both directions when IBKR provides them.
- **Open positions and working orders:** positions and orders in your paper
  account, including those entered by hand in TWS.

The page updates over a WebSocket. **Last broker update** shows when the broker
data was last read. If the live stream or broker connection is lost, the page
keeps the last snapshot visible and marks it stale. It tries to reconnect
without a reload. Before the first broker snapshot, account totals and used
budget show a dash.

## Adjust or reset the virtual budget

Enter a signed USD amount such as `-25.50`, optionally enter a note, and select
**Apply adjustment**. Select **Reset budget** and confirm to restart at the
amount in Setup; open positions still count as used. The backend records both
actions even when TWS is offline. See [Virtual budget and risk](budget.md) for
the calculation and where the data is stored.
