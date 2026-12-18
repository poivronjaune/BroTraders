# Web client

The separate "Bro Traders" web client (M0-T6). Plain HTML, CSS and a little JavaScript. No build
step, no libraries, nothing loaded from the internet. It talks to the backend through its public
API only. See the [Account page guide](../docs/user/account-page.md) and
the [Setup page guide](../docs/user/setup-page.md).

```powershell
python -m brotools.api      # the backend, in one window
python web\serve.py         # this client, in another; then open http://127.0.0.1:8080
```

## Files

| File | Role |
|---|---|
| `index.html` | The live Account home page |
| `setup.html` | The settings page |
| `config.js` | Backend port (change it only if `api.port` changed) |
| `css/style.css` | Styles, light and dark |
| `js/api.js` | The only code that calls the backend or opens its WebSocket |
| `js/account.js` | Renders live account snapshots and handles budget and broker controls |
| `js/setup.js` | The setup page: builds the form, tracks edits, saves |
| `js/fields.json` | Label, unit and help for every setting |
| `serve.py` | Static web server for this folder, on 127.0.0.1 only (Python standard library) |

## Rules for this client

- It uses the public API only. Another front end must be able to replace it.
- The backend decides what is valid. The page only checks that a number field holds a number.
- `fields.json` describes every setting. A test fails if the backend gets a setting that is not
  described there. Whether a field can be edited comes from the backend's `read_only` list.
- No `innerHTML`: values are always inserted as text. A test enforces this.
- Nothing is loaded from other sites. A test enforces this.

## Manual checklist (before accepting a change to the page)

With the backend and `serve.py` running, on Windows 11, using a copy of your settings if you
prefer:

- [ ] The page opens at <http://127.0.0.1:8080> and at <http://localhost:8080>.
- [ ] The title is "Bro Traders". The Account page shows the backend version, paper mode,
      and IBKR connection state. **Setup** opens the settings page; **Account** returns home.
- [ ] With paper TWS running, compare the summary, balances, positions, and working orders
      with TWS. Check the last update time and the CAD/USD rates in both directions.
- [ ] Click **Disconnect**: account figures remain visible but marked stale and retries pause.
      Click **Connect**: fresh data comes back without a reload.
- [ ] Try an adjustment and a reset on a test budget. Confirm they update the displayed
      budget, and cancelling the reset leaves the budget alone.
- [ ] Stop and restart the backend: the stale warning appears and then clears by itself
      after reconnection. Open a second tab and check that budget changes appear in both.
- [ ] During market hours, enter a paper order by hand in TWS. Check it appears under
      Working orders, without reloading. After a fill, check that the holdings and budget
      reflect the broker data. Read-only API can stay on for this check.
- [ ] In **Setup**, the settings and status labels still load.
- [ ] Change **Risk per trade** to `3` and Save: a green message, an amber warning, and the value
      is still `3` after reloading the page.
- [ ] Stop the backend (Ctrl+C), start it again, reload: the value is still `3`.
- [ ] `python -m brotools.common.history` shows the change, with source `platform`.
- [ ] Type `0` in Risk per trade and Save: refused, the reason shows under the field, nothing
      changes in `config\settings.yaml`.
- [ ] Type `abc` and `0,5`: the page explains, and nothing is sent.
- [ ] The Canadian block and the backend port show no input and the label "Settings file only".
- [ ] Set `block_api_orders: false` in the file, reload: it shows `OFF` and a warning, still not
      editable.
- [ ] Stop the backend and reload: a message says how to start it.
- [ ] Put `bogus: 1` at the end of the settings file and reload: the page lists the problem and
      shows no form. Remove the line afterwards.
- [ ] Set Risk per trade back to `1`.
