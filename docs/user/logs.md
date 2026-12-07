# Logs and settings history

The platform writes two records in the `LOGS` folder: what happened, and every change to your
settings. The folder stays on your computer and is not committed to Git.

Run the commands below in the `BroTraders` folder with `(.venv)` active.

## Start-up checks

```powershell
python -m brotools.common.startup
```

This loads your settings, records any change since the last time, and shows warnings. Nothing
keeps running afterwards. The [backend](start.md) runs the same checks each time it starts.

You get a warning at every start while:

- a risk setting is above its warning limit (see [Settings](settings.md));
- the Canadian marketplace block is off (`canada.block_api_orders: false`).

## Application log

File: `LOGS\brotools.log`. It is also shown on screen.

```powershell
Get-Content LOGS\brotools.log -Tail 30
```

Times are your local time with the offset from UTC. When the file reaches about 1 MB it is
renamed to `brotools.log.1` and a new one starts. Five old files are kept.

`log.level` in your settings controls the detail: `debug`, `info` (default) or `warning`.
Warnings and errors are always logged.

## Settings history

```powershell
python -m brotools.common.history
python -m brotools.common.history --last 100
```

Each line shows when the change was recorded, the setting, the old and new values, and where
it came from:

| Source | Meaning |
|---|---|
| `file` | You edited `settings.yaml` |
| `platform` | The platform saved it (through the API, which includes the [setup page](setup-page.md)) |

What to know about edits made by hand:

- They are recorded at the next start-up check, with that time, not the time you saved the
  file.
- Only the difference from the last record is kept. A value changed and changed back between
  two starts does not appear.
- `python -m brotools.common.settings` only checks the file. It records nothing.

The first start records every setting, shown with `(not recorded)` as the old value. Invalid
settings are logged as an error and not recorded.

## Files

| File | Content |
|---|---|
| `LOGS\brotools.log` | Application log |
| `LOGS\settings_history.jsonl` | The history, one change per line |
| `LOGS\settings_last.json` | The values last recorded |

The history is a record you cannot rebuild. Back up the `LOGS` folder and do not delete it to
save space: only the old `brotools.log` files are safe to remove.
