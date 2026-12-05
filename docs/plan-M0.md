# Plan: M0 Foundation

Status: proposed, for review. No code is written until this plan is accepted.

## 1. Outcome

On your Windows 11 computer you can install the project, run its tests, start the backend, open
a setup page in the browser and change settings safely. Nothing connects to IBKR yet.

Not in M0: IBKR connection and account view (M1), orders, risk checks and journal (M2),
simulator and data import (M3).

## 2. Decisions to confirm

| # | Decision | Recommendation | Alternative |
|---|---|---|---|
| D1 | Python version | 3.12 | 3.13 |
| D2 | Package and environment tool | `uv`, with a lock file | `pip` and `venv` |
| D3 | Web client | Plain HTML and a little JavaScript, served separately from the backend, no build step | Server-rendered separate web app |
| D4 | Network access in M0 | This computer only; remote access waits for login and encryption | Build login now |
| D5 | Canadian override on the setup page | Shown with its state, changed only in the settings file | Editable on the page, with confirmation |
| D6 | Package name | `brotraders` | Another name |

## 3. Proposed layout

```
pyproject.toml
config/            settings.example.yaml (your settings.yaml is not committed)
src/brotraders/    broker data calendar scanner strategy risk
                   trading portfolio journal backtest api common
web/               separate web client
tests/             one folder per module
docs/              PRD, plans, practices, user guide
```

Packages for later milestones start empty. `common` (settings, logging) is an addition to the
module list in PRD 4.1.

## 4. Tasks

### M0-T1 Project structure and tests

- **PRD:** 4.1 Modules; 18 Project practices
- **Branch:** `Fresh/feature/project-structure`
- **Depends on:** this plan
- **Scope:** layout above, `pyproject.toml`, pytest, `.gitignore` update.
- **Note:** `.gitignore` ignores `DATA/`. On Windows this can also hide the `data` package, so
  the ignore rules must apply to the repository root only (`/DATA/`).
- **Done when:** a fresh clone installs and `pytest` passes; every package imports; Git tracks
  the `data` package.
- **Tests:** package import test.
- **User documentation:** `docs/user/install.md`.

### M0-T2 Settings

- **PRD:** 1 (everything is a parameter); 2 Operating mode; 5 IBKR connection; 8 Risk
  management; 9 Commissions; 13.1 data folder
- **Branch:** `Fresh/feature/settings`
- **Depends on:** M0-T1
- **Scope:** YAML settings, validation, defaults, warnings for aggressive values.

| Setting | Default |
|---|---|
| Account mode | paper (live cannot be enabled in M0) |
| Connection | TWS or IB Gateway, host and port |
| Virtual budget | 5000 USD |
| Risk per trade / daily loss limit | 1% / 3% |
| Open positions / maximum in one position | 3 / 40% |
| Commission plan | Fixed, with the rates in PRD 9 |
| Cost warning | 10% of risk |
| Canadian marketplace block | on |
| Data folder | local path |

- **Proposed warnings:** risk per trade above 2%, daily loss limit above 6%, more than 5 open
  positions, more than 50% in one position.
- **Done when:** defaults load; invalid values are rejected with a clear message; aggressive
  values load with a warning.
- **Tests:** defaults, invalid values, warning limits, saving and reloading.
- **User documentation:** `docs/user/settings.md`.

### M0-T3 Logging and settings history

- **PRD:** 2 (override is logged, agreed in the interview); 8 (settings are recorded)
- **Branch:** `Fresh/feature/logging`
- **Depends on:** M0-T2
- **Scope:** application log; history of each settings change (time, old value, new value);
  warning when the Canadian override is active. The trade journal itself is M2.
- **Done when:** a change appears in the history; the override produces a warning at start.
- **Tests:** history records, override warning.
- **User documentation:** `docs/user/logs.md`.

### M0-T4 Broker interface and clock

- **PRD:** 5 IBKR connection; 6 Offline development (replaceable interfaces)
- **Branch:** `Fresh/feature/broker-interface`
- **Depends on:** M0-T1
- **Scope:** definitions of account, position and order data; broker operations; clock
  interface with a real clock. No IBKR code, simulator or test stand-ins.
- **Done when:** the interface is reviewed by you and has no `ib_async` types in it.
- **Tests:** data validation and real clock.
- **User documentation:** none needed, since nothing changes for the user.

### M0-T5 Backend API

- **PRD:** 4 Architecture and interface
- **Branch:** `Fresh/feature/api-skeleton`
- **Depends on:** M0-T2, M0-T3
- **Scope:** FastAPI service with status, read settings and update settings. Listens on this
  computer only. Accepts changes only from the configured web client origin, so another web
  page open in your browser cannot change settings.
- **Done when:** the backend runs with no web client; invalid or foreign-origin changes are
  refused.
- **Tests:** each endpoint, validation errors, origin and host checks.
- **User documentation:** `docs/user/start.md`.

### M0-T6 Web setup page

- **PRD:** 4 (independent, light web client); 17 (setup section in the foundation)
- **Branch:** `Fresh/feature/web-setup`
- **Depends on:** M0-T5
- **Scope:** page that shows and updates settings through the public API only, with warnings
  and the account mode clearly shown.
- **Done when:** a change made on the page is saved, logged and still there after a restart.
- **Tests:** API behaviour is covered in M0-T5; a short manual checklist covers the page.
- **User documentation:** `docs/user/setup-page.md`.

## 5. Order and merging

T1, then T2 and T4, then T3, T5 and T6. You merge each branch into `NewStart` before a task
that depends on it starts.

## 6. M0 is complete when

- All tasks are merged and tests pass on your computer.
- Following only `docs/user/`, a new user can install, start and configure the platform.

Development here runs on Linux, so Windows 11 behaviour is confirmed by your own checks.
