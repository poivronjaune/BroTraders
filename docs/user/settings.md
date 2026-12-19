# Settings

All settings are in one file, `config/settings.yaml`. It stays on your computer and is not
committed to Git. The connection settings are used to [connect to IBKR](connect.md). No
setting can place an order yet.

Run the commands below in the `BroTraders` folder with `(.venv)` active. See
[Install and test](install.md).

## Create your settings file

```powershell
python -m brotools.common.settings --init
notepad config\settings.yaml
```

`--init` copies `config/settings-example.yaml`. It never overwrites an existing file. If
`config/settings.yaml` is missing, the backend starts with built-in defaults and logs the
command above. If the file exists but is invalid, the backend lists the errors and stops.

## Check your settings

```powershell
python -m brotools.common.settings
```

This shows every setting in use, the port, the data folder and any warnings. If a value is
invalid, it lists each problem and uses nothing from the file.

Changes are recorded at the next start-up check. See [Logs and settings history](logs.md).

## Writing the file

- Format: `name: value`, indented with spaces under its section. Do not use tabs.
- A line you leave out keeps its default.
- Percentages are plain numbers: `1` means 1%. Do not type the `%` sign.
- Write numbers without quotes, commas or currency signs: `5000`, not `"5,000$"`.
- A misspelled or repeated name is rejected, so a setting is never silently ignored.

## Settings

### Account

| Setting | Default | Meaning |
|---|---|---|
| `account.mode` | `paper` | Only `paper` is accepted. Live trading cannot be enabled yet |
| `account.virtual_budget_usd` | `5000` | Amount in USD that the platform treats as your budget |
| `account.paper_order_verification` | `false` | Settings-file-only opt-in for supervised [paper order verification](paper-trading.md#approve-a-paper-bracket) |

### Connection

| Setting | Default | Meaning |
|---|---|---|
| `connection.application` | `tws` | `tws` (Trader Workstation) or `gateway` (IB Gateway) |
| `connection.host` | `127.0.0.1` | Computer running that application. `127.0.0.1` is this one |
| `connection.tws_port` | `7497` | API port used with `tws` |
| `connection.gateway_port` | `4002` | API port used with `gateway` |
| `connection.client_id` | `0` | Number that identifies the platform to TWS (0 to 999999). `0` also sees orders entered by hand |
| `connection.retry_seconds` | `10` | Wait before trying to connect again (1 to 3600) |

An older version of the platform rejects `client_id` and `retry_seconds` as unknown. If you go
back to one, remove those lines.

The defaults are IBKR's paper trading ports
([IBKR reference](https://www.interactivebrokers.com/docs/tws-api/doc/synchronous-api/connect-start-connection)).
The default live ports, 7496 and 4001, are rejected.

Ports can be changed inside TWS and IB Gateway, so a port number alone does not prove that an
account is a paper account. Log in with your paper trading login.

### Risk

| Setting | Default | Warns when | Meaning |
|---|---|---|---|
| `risk.risk_per_trade_pct` | `1` | above 2 | Loss if the stop is hit, as a share of the budget |
| `risk.daily_loss_limit_pct` | `3` | above 6 | Loss in one day that stops new entries |
| `risk.max_open_positions` | `3` | above 5 | Positions open at the same time (1 to 1000) |
| `risk.max_position_pct` | `40` | above 50 | Largest position, as a share of the budget |

With the default budget of USD 5000: USD 50 risk per trade, USD 150 daily loss limit and
USD 2000 in one position.

A value above its warning limit is accepted and reported as a warning. A value exactly at the
limit gives no warning. The warning limits themselves cannot be changed.

The limits apply to trade previews and are checked again before paper approval.

### Commissions

| Setting | Default | Meaning |
|---|---|---|
| `commissions.plan` | `fixed` | `fixed` or `tiered`: the plan on your IBKR account |
| `commissions.cost_warning_pct_of_risk` | `10` | Trade previews warn when estimated costs exceed this share of the risk |

Rates for US stocks, used for estimates:

| Setting | `fixed` | `tiered` |
|---|---|---|
| `commissions.us.<plan>.per_share_usd` | `0.005` | `0.0035` |
| `commissions.us.<plan>.min_per_order_usd` | `1.00` | `0.35` |
| `commissions.us.<plan>.max_pct_of_trade` | `1` | `1` |

These rates were read on 2026-12-04 and can change. Check
[IBKR's commission page](https://www.interactivebrokers.ca/en/pricing/commissions-stocks.php).
Regulatory, exchange and clearing fees are not included in these settings.

### Canadian marketplace block

| Setting | Default | Meaning |
|---|---|---|
| `canada.block_api_orders` | `true` | Block API orders on Canadian marketplaces |

Set it to `false` only if the Canadian restriction does not apply to you, for example if you
are not a Canadian resident. While it is `false`, a warning is shown. See
[IBKR's restriction](https://www.interactivebrokers.com/docs/web-api/v1/requirements-limitations/canadian-residents-restricted-from-programmatically-trading-canadian-products).

### Data

| Setting | Default | Meaning |
|---|---|---|
| `data.folder` | `DATA` | Folder for downloaded price data |
| `data.historical` | `HISTDATA` | Folder for the canonical `historical.db` database |

A relative path starts at the `BroTraders` folder. For a full Windows path, use no quotes or
single quotes. Double quotes treat `\` as a special character.

```yaml
data:
  folder: D:\Market Data
```

The folder is not created or read yet.

### Log

| Setting | Default | Meaning |
|---|---|---|
| `log.level` | `info` | Detail of the application log: `debug`, `info` or `warning`. See [Logs](logs.md) |

### API

The [backend](start.md) reads these when it starts. Change them in the file only, then restart
it.

| Setting | Default | Meaning |
|---|---|---|
| `api.port` | `8000` | Port the backend listens on, on this computer |
| `api.web_origins` | `http://127.0.0.1:8080` and `http://localhost:8080` | Web client addresses allowed to change settings |

An origin is written `http://127.0.0.1:port` or `http://localhost:port`, with no path and no
final `/`.

An older version of the platform rejects the `api` section as unknown. If you go back to one,
remove that section.

## Problems

| Message contains | What to do |
|---|---|
| `unknown setting` | Check the spelling, and that the line is under the right section |
| `appears twice` | Merge the two entries |
| `expected indented` | A section name has nothing valid under it. Add lines or delete the section name |
| `cannot read the file` | The YAML is malformed. The message gives the line and column |
| `live trading` | Use your paper trading port |

To start over, delete `config\settings.yaml` and run the `--init` command again.

## Note on saving

When the platform saves settings (through the [API](start.md) or the [setup page](setup-page.md)), it
writes every setting and removes your comments. The example file keeps them.
