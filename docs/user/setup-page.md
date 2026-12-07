# The setup page

The setup page ("Bro Traders") shows your settings and lets you change them in the browser.
Nothing connects to IBKR, and no order can be placed.

All commands are for PowerShell, in the `BroTraders` folder with `(.venv)` active. See
[Install and test](install.md). After an update, install again first.

## Open it

Two programs run side by side, each in its own PowerShell window:

1. The backend (see [Start the backend](start.md)):

   ```powershell
   python -m brotools.api
   ```

2. The web page server:

   ```powershell
   python web\serve.py
   ```

   It prints `Bro Traders web page: http://127.0.0.1:8080`.

Then open <http://127.0.0.1:8080> in your browser. Leave both windows open while you use the
page. Press Ctrl+C in a window to stop it.

The page works with no internet connection: it loads nothing from other sites.

## What you see

At the top, four labels:

| Label | Meaning |
|---|---|
| Version | Version of the running backend |
| Account: PAPER | The account mode. Only paper trading exists for now |
| IBKR: not connected | The IBKR connection comes in a later milestone |
| Backend | When the backend started, or `not reachable` if it is not running |

Below them are your settings, grouped as in [Settings](settings.md). Each has a short
explanation. A **Warnings** box appears at the top when a setting is risky (see
[Settings](settings.md)), and the setting itself is marked in amber.

## Change a setting

1. Type the new value. The setting gets a blue bar and the page counts your unsaved changes.
2. Press **Save changes**. The page sends only what you changed.
3. A green message lists each change, for example `Risk per trade: 1 -> 2`. The change is saved
   in `config\settings.yaml` and written to the [settings history](logs.md).

**Discard changes** puts the saved values back.

- Write numbers with a dot and without separators: `2500.50`, not `2 500,50` or `2,500`.
  Whole-number settings (positions, ports) accept whole numbers only.
- The backend checks every value. If one is refused, nothing is saved: the page shows the
  reason under that setting and keeps what you typed.
- A risky value is accepted and saved, with a warning.
- Saving removes the comments from `settings.yaml`.
- If you change the file by hand, the page shows the new values within about ten seconds, unless
  you have unsaved changes in the page, which are never replaced.

## Settings the page cannot change

Shown with a grey **Settings file only** label, or **Fixed** for the account mode:

| Setting | Why |
|---|---|
| Account mode | Live trading cannot be enabled yet |
| Canadian marketplace block | The override is a decision for you, made in the file. The page only shows it: while it is `OFF`, a warning is shown and logged at each start |
| Backend port, allowed web addresses | Read when the backend starts. A web page must not be able to change them |

To change these, edit `config\settings.yaml` (see [Settings](settings.md)), then restart the
backend.

## Use another port

The page is served on port 8080, which `api.web_origins` allows. To use another port, add its
origin to `api.web_origins` in `config\settings.yaml`, restart the backend, then start the page
with `python web\serve.py --port 8081`.

If you change `api.port`, edit the number in `web\config.js` too.

## Problems

| What you see | What to do |
|---|---|
| `Cannot start the web server` | Port 8080 is in use. Close the other window, or use another port (above) |
| The page says the backend is not running | Start it: `python -m brotools.api`. The page checks again by itself |
| `Backend: not reachable` after a change of `api.port` | Edit the port in `web\config.js` |
| The settings file is invalid | The page lists the problems. Correct `config\settings.yaml`, then reload the page |
| `Changes are accepted from the web client only` | You opened the page at another address or port. Use <http://127.0.0.1:8080> or <http://localhost:8080> |
| `Open this page through the web server` | You opened `index.html` as a file. Start `python web\serve.py` and use the address above |
| The page looks old after an update | Reload with Ctrl+F5 |

Requests from a wrong address, and settings that cannot be saved, are written to
`LOGS\brotools.log` (see [Logs](logs.md)).
