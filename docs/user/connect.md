# Connect to IBKR

The platform connects to your **paper** account through Trader Workstation (TWS) or IB
Gateway, which must be running and logged in. For now a command tests the connection. It reads
only the account identifier and places no order.

## Set up TWS or IB Gateway (once)

1. Log in with your **paper trading** login.
2. Open the API settings:
   - TWS: **File > Global Configuration > API > Settings**
   - IB Gateway: **Configure > Settings > API > Settings**
3. In TWS, check **Enable ActiveX and Socket Clients**. IB Gateway has this always on.
4. Check the **Socket port**: `7497` for TWS paper, `4002` for IB Gateway paper.
5. Leave **Allow connections from localhost only** checked.
6. Leave **Read-Only API** checked if it is. The platform sends no order yet.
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

## Problems

| Message contains | What to do |
|---|---|
| `Cannot reach` | Start and log in to TWS or IB Gateway. Check the API settings and port above |
| `No answer` | Wait for the login to finish, and accept any connection window in TWS |
| `already in use` | Close the other program using that client ID, or change `connection.client_id` |
| `not logged in to a paper account` | Log out and log in with your paper trading login |

For more detail, add `--verbose`.

The platform treats an account as paper only if its identifier starts with `D`.
