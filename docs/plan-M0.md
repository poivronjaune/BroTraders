# Plan: M0 Foundation

Status: proposed, for review. No code is written until this plan is accepted.

## 1. Outcome

On your Windows 11 computer you can install the project, run its tests, start the backend, open
a setup page in the browser and change settings safely. Nothing connects to IBKR yet.

Not in M0: IBKR connection and account view (M1), orders, risk checks and journal (M2),
simulator and data import (M3).

## 2. Decisions

| # | Topic | Decision |
|---|---|---|
| D1 | Python version | 3.13, provided `ib_async` is compatible |
| D2 | Packaging | `pip` and `venv`, configured in `pyproject.toml` |
| D3 | Web client | Plain HTML, CSS and a little JavaScript, served separately from the backend, no build step |
| D4 | Network access | This computer only |
| D5 | Canadian override | Shown on the web page only; the page cannot change it (it is set in the settings file) |
| D6 | Names | Python package `brotools`; project `BroTraders`; the web interface shows "Bro Traders" |

D1 check (2026-12-05): `ib_async` 3.0.0 requires Python 3.11 or later and lists 3.13. It
installed and imported on Python 3.13.18 on Linux, next to FastAPI, Pydantic and PyYAML. Not
yet tested: Windows 11 and a live TWS or IB Gateway connection (M1).

Proposed with D2: a file of exact dependency versions (`requirements-lock.txt`), so that
installs are repeatable.

## 3. Layout and versions

```
pyproject.toml     project settings, dependencies and version
config/            settings.example.yaml (your settings.yaml is not committed)
src/brotools/      broker data calendar scanner strategy risk
                   trading portfolio journal backtest api common
web/               separate web client (HTML, CSS, JavaScript)
tests/             one folder per module
docs/              PRD, plans, practices, user guide
```

Packages for later milestones start empty. `common` (settings, logging) is an addition to the
module list in PRD 4.1.

### Version numbers

- Format `major.minor.build`, starting at `0.0.1`. No further parts.
- Each merged milestone task increases only the build number.
- The version is defined once, in `pyproject.toml`, and shown by the API and web interface.
- A number is given in merge order. Expected: M0-T1 is `0.0.1`, and each later task adds one.
- Proposed: minor increases when a whole milestone is accepted (M0 accepted gives `0.1.0`),
  with build back to 0. Major becomes 1 when live trading is first released.

## 4. Tasks

### M0-T1 Project structure and tests

- **PRD:** 4.1 Modules; 18 Project practices
- **Branch:** `Fresh/feature/project-structure`
- **Depends on:** this plan
- **Scope:** layout above, `pyproject.toml` with version `0.0.1`, `venv` setup, pytest,
  `.gitignore` update.
- **Note:** `.gitignore` ignores `DATA/`. On Windows this can also hide the `data` package, so
  the ignore rules must apply to the repository root only (`/DATA/`).
- **Done when:** a fresh clone installs in a new `venv` with `pip` and `pytest` passes; every package imports; Git tracks
  the `data` package.
- **Tests:** package import and version tests.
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
- **Scope:** FastAPI service with status (including version), read settings and update settings. Listens on this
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
- **Scope:** page titled "Bro Traders", styled with CSS, that shows and updates settings
  through the public API only, with warnings, the account mode and the version clearly shown.
  The Canadian override is shown but cannot be changed here.
- **Done when:** a change made on the page is saved, logged and still there after a restart.
- **Tests:** API behaviour is covered in M0-T5; a short manual checklist covers the page.
- **User documentation:** `docs/user/setup-page.md`.

## 5. Order and merging

T1, then T2 and T4, then T3, T5 and T6. You merge each branch into `NewStart` before a task
that depends on it starts.

## 6. M0 is complete when

- All tasks are merged and tests pass on your computer.
- `ib_async` installs and imports on your computer with Python 3.13.
- Following only `docs/user/`, a new user can install, start and configure the platform.

Development here runs on Linux, so Windows 11 behaviour is confirmed by your own checks.
