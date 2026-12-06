# Install and test (Windows 11)

This installs the project and runs its tests. Nothing connects to IBKR, and no order can be
placed. TWS or IB Gateway is not needed yet.

All commands are for PowerShell.

## 1. Requirements

- **Python 3.13** (64-bit), from [python.org](https://www.python.org/downloads/windows/).
  Other Python versions are not supported.
- **Git**, from [git-scm.com](https://git-scm.com/download/win).
- An internet connection.

Check both:

```powershell
py -3.13 --version
git --version
```

## 2. Download

```powershell
git clone https://github.com/poivronjaune/BroTraders.git
cd BroTraders
git switch NewStart
```

To test a task before it is merged, switch to its branch instead of `NewStart`, for example:

```powershell
git switch Fresh/feature/M0-T3-logging
```

## 3. Create the virtual environment

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
```

The prompt now starts with `(.venv)`.

If PowerShell refuses to run the script, allow scripts for this window only, then activate
again:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned
.\.venv\Scripts\Activate.ps1
```

## 4. Install

```powershell
python -m pip install -r requirements-lock.txt
python -m pip install --no-deps -e .
```

The first command installs the exact library versions of this project. The second installs
the project itself.

## 5. Test

```powershell
pytest
```

All tests should pass, with no failures or errors. Next, see [Settings](settings.md), then
[Start the backend](start.md).

Check the installed version:

```powershell
python -c "import brotools; print(brotools.__version__)"
```

## Update later

With the virtual environment active, in the `BroTraders` folder. To move to another branch,
run `git fetch` and `git switch <branch>` in place of `git pull`.

```powershell
git pull
python -m pip install -r requirements-lock.txt
python -m pip install --no-deps -e .
pytest
```

## Problems

| What you see | What to do |
|---|---|
| `py` is not recognized, or no Python 3.13 found | Install Python 3.13, then open a new PowerShell window |
| `requires a different Python` | Delete the `.venv` folder and repeat step 3 with `py -3.13` |
| `No module named 'brotools'` | The project is not installed. With `(.venv)` active, run `python -m pip install --no-deps -e .` |
| `test_version_matches_pyproject` fails | Run `python -m pip install --no-deps -e .` again |
| Tests in `test_repository.py` are skipped | The folder is not a Git clone, or Git is not installed |

## For maintainers: changing libraries

Edit the dependencies in `pyproject.toml`, then rebuild the lock file with
[uv](https://docs.astral.sh/uv/) so that it covers Windows and Linux:

```powershell
python -m pip install uv
uv pip compile pyproject.toml --extra dev --universal --python-version 3.13 -o requirements-lock.txt
```
