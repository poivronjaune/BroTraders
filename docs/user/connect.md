# Connect to IBKR

The platform connects to your **paper** account through Trader Workstation (TWS) or IB
Gateway, which must be running and logged in. Commands can test the connection and print the
account data. They only read: no order is placed, changed or cancelled.

## Set up TWS or IB Gateway (once)

1. Log in with your **paper trading** login.
2. Open the API settings:
   - TWS: **File > Global Configuration > API > Settings**
   - IB Gateway: **Configure > Settings > API > Settings**
3. In TWS, check **Enable ActiveX and Socket Clients**. IB Gateway has this always on.
4. Check the **Socket port**: `7497` for TWS paper, `4002` for IB Gateway paper.
5. Leave **Allow connections from localhost only** checked.
6. Keep **Read-Only API** checked for account reads, trade previews and journaling.
   For a supervised [paper bracket check](paper-trading.md#approve-a-paper-bracket),
   uncheck it in the **paper** session only and reconnect the backend.
7. Apply.

IBKR's instructions:
[TWS configuration for API use](https://www.interactivebrokers.com/docs/tws-api/doc/tws-settings/tws-configuration-for-api-use/introduction).

If you use IB Gateway or another port, change the [connection settings](settings.md).

## Test the connection

In the `BroTraders` folder with `(.venv)` active:

```powershell
python -m brotools.broker.check
```

Success looks like this, after some log lines:

```
Connecting to TWS at 127.0.0.1:7497 ...
Connected to paper account DU1234567
Disconnected
```

## Stay connected

```powershell
python -m brotools.broker.check --watch
```

It keeps the connection, and tries again every 10 seconds (`connection.retry_seconds`) when
TWS is closed or restarts. Each reason for failing is reported once. Stop with `Ctrl+C`.
Messages also go to the [application log](logs.md).

## Print the account data

With TWS logged in to paper:

```powershell
python -m brotools.broker.account
```

The command connects, prints the net liquidation value, cash, buying power, today's profit and
loss, balances with their exchange rates, positions, working orders and recent fills, then
listens for a few seconds for live updates. Use `--watch` to keep showing updates until
`Ctrl+C`. Add `--verbose` for the messages from `ib_async`.

Amounts are in the account's base currency (CAD in the example below). Each balance also
shows the rate IBKR sends, for example `1 USD = 1.44774 CAD`. A rate that IBKR did not send is
left out rather than guessed. Daily profit and loss comes from IBKR's live PnL subscription;
it can first appear as a live update just after the snapshot.

```
Account: DU6285381, base currency CAD
  Net liquidation: 5520.36
  Cash:            5521.87
  Buying power:    18293.63
  Daily PnL:       0.0
  Balance:         6811.19 CAD (1 CAD = 1 CAD)
  Balance:         -890.4758 USD (1 USD = 1.44774 CAD)

Positions:
  (none)

Open orders:
  (none)

Fills:
  (none)
```

Working orders include orders entered by hand in TWS, not only those sent by the platform.
Fills and commissions may arrive separately: a commission is shown when IBKR has sent it.
This command does not send orders.

## Checklist for this version

| # | Do | Expect |
|---|---|---|
| 1 | Run the test with TWS logged in to paper | `Connected to paper account D...` |
| 2 | Close TWS and run the test | `Failed. Cannot reach TWS ...` |
| 3 | Run `--watch` with TWS closed, then start TWS | It connects by itself |
| 4 | With `--watch` connected, close TWS, then start it again | Reports the loss, then reconnects |
| 5 | With `--watch` connected, run the test in a second window | Refused: client ID 0 is already in use |
| 6 | Optional: unplug the network while connected, then restore it | Warns that TWS lost its connection to IBKR |
| 7 | Leave `--watch` running over the daily restart of TWS | It reconnects |
| 8 | Run `python -m brotools.broker.account` | Values match the TWS account window; rates are shown for each currency |
| 9 | Enter an order by hand in TWS, then run the command again | The order is listed as working, with no platform reference |
| 10 | Keep `--watch` running while that order fills and a commission appears | Fill and commission are printed as live events |
| 11 | Run the command with Read-Only API enabled | The same data is still readable |

For read-only contract lookup and a paper verification checklist, see
[Paper trading: instruments, hours and risk preview](paper-trading.md).

## Problems

| Message contains | What to do |
|---|---|
| `Cannot reach` | Start and log in to TWS or IB Gateway. Check the API settings and port above |
| `No answer` | Wait for the login to finish, and accept any connection window in TWS |
| `already in use` | Close the other program using that client ID, or change `connection.client_id` |
| `not logged in to a paper account` | Log out and log in with your paper trading login |

For more detail, add `--verbose`.

The platform treats an account as paper only if its identifier starts with `D`.
