# Start the backend

Web pages and other tools talk to the backend through its API. In paper mode,
it connects to TWS or IB Gateway automatically, even when the
[Account page](account-page.md) is closed. See [Connect to IBKR](connect.md) for TWS setup.
Use `backend --simulated` for the [offline simulator](simulator.md), which has no paper-order routes.

All commands are for PowerShell, in the `BroTraders` folder with `(.venv)` active. See
[Install and test](install.md). After an update, install again before starting.

## Start and stop

```powershell
backend
```

It runs the start-up checks (see [Logs](logs.md)), then waits for requests. This line means
it is ready:

```
Uvicorn running on http://127.0.0.1:8000 (Press CTRL+C to quit)
```

Leave the window open while you use it. Press Ctrl+C to stop. If the settings file is invalid,
the backend lists the problems and does not start.
If `config/settings.yaml` is missing, the backend starts with built-in defaults and logs
how to [create your local settings file](settings.md#create-your-settings-file).
If TWS is offline, the backend remains usable and retries every `connection.retry_seconds`.

The first start after an update can log new settings as changed `from null`. These are
settings that did not exist before, recorded with their values.

## Check that it runs

Open <http://127.0.0.1:8000/api/status> in your browser, or in a second PowerShell window:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/status
```

| Field | Meaning |
|---|---|
| `version` | Version of the running backend |
| `account_mode` | `paper` or `simulated`. Empty if the settings file is invalid |
| `broker` | `not_connected`, `connecting` or `connected` |
| `connection` | IBKR state, paper account identifier when known, and any connection message |
| `settings_ok`, `problems` | Whether the settings file is valid, and what is wrong |
| `warnings` | Aggressive or risky settings (see [Settings](settings.md)) |
| `time`, `started_at` | Backend time now and when it started, in UTC |

## Read the account and manage the virtual budget

```powershell
$api = "http://127.0.0.1:8000/api"
$web = @{ Origin = "http://127.0.0.1:8080" }
Invoke-RestMethod "$api/account"
Invoke-RestMethod "$api/broker/disconnect" -Method Post -Headers $web
Invoke-RestMethod "$api/broker/connect" -Method Post -Headers $web
Invoke-RestMethod "$api/budget/adjustment" -Method Post -Headers $web `
    -ContentType "application/json" -Body '{"amount_usd":"-25.50","note":"Missed fill"}'
Invoke-RestMethod "$api/budget/reset" -Method Post -Headers $web `
    -ContentType "application/json" -Body '{"note":"New tracking period"}'
```

Disconnect pauses automatic retries until Connect or a backend restart. Connect starts or
resumes retries; use `/api/status` to see when the connection is ready.
The [budget](budget.md) remains available while disconnected. The account response marks
last-known broker data with `stale` and `stale_reason`; `broker_updated_at` is empty before
the first snapshot. Money and quantities are JSON strings to preserve decimal precision.

The WebSocket at `ws://127.0.0.1:8000/api/stream` sends an initial
`{"type":"snapshot","data":{...}}` message and more snapshots as account, connection or
budget data changes. `data` has the same shape as `GET /api/account`. The stream is
read-only and requires an allowed `Origin`. Use the configured port if it differs.

## Read the settings

```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/settings | ConvertTo-Json -Depth 6
```

## Change a setting

The [setup page](setup-page.md) does this for you. By hand, send only what you want to change:

```powershell
$web = @{ Origin = "http://127.0.0.1:8080" }
$change = '{"risk": {"risk_per_trade_pct": 0.5}}'
Invoke-RestMethod http://127.0.0.1:8000/api/settings -Method Patch -Headers $web `
    -ContentType "application/json" -Body $change | ConvertTo-Json -Depth 6
```

The answer lists what changed and any warnings. The change is saved in `config\settings.yaml`
and written to the [settings history](logs.md).

- Nothing is saved if any value in the request is invalid.
- Saving writes every setting and removes your comments from the file.
- `canada.block_api_orders`, `api.port` and `api.web_origins` can only be changed by editing
  the file.

## Who can use it

- Only this computer. The backend listens on `127.0.0.1` and has no option to do otherwise.
- Changes and WebSocket connections are accepted only with the `Origin` of the web client
  (`api.web_origins`). A browser
  adds it by itself, so another web page open in your browser cannot change your settings.
- This protects against web pages, not against other programs on your computer. Such a program
  can send the same header, or edit the settings file.

There is no password yet.

## After editing the file by hand

The backend reads the file at each request, so most edits show at once. Restart it:

- after editing `api.port`, `api.web_origins` or `log.level` by hand, or after changing
  the `connection` settings;
- to record your edit in the history (it is also recorded at the next change made through the
  API).

## Problems

| What you see | What to do |
|---|---|
| `No module named 'fastapi'` or `'uvicorn'` | Install again: see "Update later" in [Install and test](install.md) |
| `error while attempting to bind` | The port is in use. Close the other backend window, or change `api.port` |
| `Invalid settings in ...` | Correct the listed lines, then start again |
| `403`: Changes are accepted from the web client only | Add the `Origin` header shown above, matching `api.web_origins` |
| `400`: not addressed to this computer | Use `127.0.0.1` or `localhost` in the address |
| `409`: the settings file is invalid | Run `python -m brotools.common.settings` to see the problems |

Refused requests are also written to `LOGS\brotools.log`.
