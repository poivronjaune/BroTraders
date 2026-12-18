# Virtual budget and risk

The virtual budget is a USD tracking amount for your paper account. It starts at
the amount in settings (default: 5,000 USD), then follows IBKR's net realized
results and any manual adjustments. The platform records reported commissions
and shows them by currency. It uses the broker's realized result as reported,
without subtracting the commission again.

Used budget includes the cost of open positions and the remaining value of
working entry orders, including ones entered by hand. Market price changes don't
change position cost. Orders that close existing exposure don't reserve budget
for the shares they close. Available budget is budget minus used and can be
negative. If a position or entry order cannot be valued, the used amount is marked
incomplete. This includes entries for instruments whose order value Bro Traders
cannot calculate, such as options.
The unfilled portion of a partially filled entry still reserves budget. Its
linked protective exits do not create another entry. When linked exits compete
for the same closing shares, those shares are counted once.

## Read or change the budget

From the project folder with your virtual environment active:

```powershell
python -m brotools.portfolio --live
python -m brotools.portfolio --adjust=-25.50 --note "Book missed fill"
python -m brotools.portfolio --reset --note "Start a new tracking period"
python -m brotools.portfolio
```

`--live` reads the paper account and records recent fills. You can run it after
closing a position in TWS, including one opened before you first ran the
platform. IBKR decides how far back fills are available. If a fill is no longer
available, use a manual adjustment. Running the command again won't count the
same fill twice. A fill's reported result is converted once using the available
IBKR rate when recorded. If the rate is missing, the result is flagged and
converted once the rate becomes available.

Reset starts at the current settings amount. Previous fills, resets and
adjustments remain in the local SQLite file `DATA/portfolio.db`, which Git
ignores. Open positions still count as used after a reset. Run the command
without arguments to check the saved budget without connecting to TWS.

## Read the risk figures

Open risk is the distance from current price to the working stop times the
number of shares it covers. Shares without protection count at their full
market value. Missing prices or rates are flagged separately.

The daily loss limit compares IBKR's profit and loss for the day, converted to
USD, with the configured percentage of the current budget (default: 3%).
[Trade preview](paper-trading.md#preview-a-long-bracket) blocks at or above
that loss and when the daily P&L is unavailable. A breach observed during the
US regular session is [recorded for the rest of that trading day](journal.md),
even if P&L recovers or the backend restarts. During enabled paper verification,
the backend also attempts [targeted entry cancellation](paper-trading.md#approve-a-paper-bracket).

Preview sizing uses the current budget for position and per-trade risk limits.
It includes estimated entry commission when checking remaining virtual budget
and IBKR buying power. It includes both entry and stop-exit commissions in the
estimated loss at the stop. Open positions and pending entries count toward the
open-position limit, with one slot per contract even when an entry is partially
filled. Unpriced or unconverted exposure is a block; preview does not place a trade.

The live command waits briefly for IBKR's first P&L update. If it doesn't
arrive, daily loss status is unavailable even when balances and budget are shown.
