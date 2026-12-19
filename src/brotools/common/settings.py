"""Platform settings: YAML file, validation, defaults and warnings (M0-T2).

Settings are read from ``config/settings.yaml``. A setting that is not in the
file keeps its default. Invalid values are rejected; aggressive values are
accepted and reported by :func:`check_warnings`.

Check your settings from the command line::

    python -m brotools.common.settings
"""

import argparse
import os
import re
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

# The project is installed in editable mode (docs/user/install.md), so this file
# sits in <project>/src/brotools/common/.
PROJECT_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_PATH = PROJECT_ROOT / "config" / "settings.yaml"
EXAMPLE_PATH = PROJECT_ROOT / "config" / "settings-example.yaml"

# IBKR default API ports for live accounts: TWS 7496, IB Gateway 4001.
LIVE_PORTS = (7496, 4001)

# Values above these limits load with a warning (PRD 8).
WARN_RISK_PER_TRADE_PCT = 2.0
WARN_DAILY_LOSS_LIMIT_PCT = 6.0
WARN_MAX_OPEN_POSITIONS = 5
WARN_MAX_POSITION_PCT = 50.0

Amount = Annotated[float, Field(gt=0)]
Cost = Annotated[float, Field(ge=0)]
Percent = Annotated[float, Field(gt=0, le=100)]
Port = Annotated[int, Field(ge=1, le=65535)]
Text = Annotated[str, Field(min_length=1)]

# A web origin of this computer, written as a browser sends it.
ORIGIN_PATTERN = re.compile(r"http://(127\.0\.0\.1|localhost)(:[1-9]\d{0,4})?")


class SettingsError(Exception):
    """The settings cannot be used. ``problems`` lists one message per fault."""

    def __init__(self, source: str, problems: list[str]):
        self.source = source
        self.problems = problems
        lines = "\n".join(f"  - {problem}" for problem in problems)
        super().__init__(f"Invalid settings in {source}:\n{lines}")


class _Section(BaseModel):
    # strict: no silent conversion, for example of "yes" or "2" into a number.
    # forbid: a misspelled name is an error, not a silently ignored line.
    model_config = ConfigDict(
        strict=True, extra="forbid", frozen=True, allow_inf_nan=False
    )


class AccountSettings(_Section):
    mode: Literal["paper"] = "paper"  # live cannot be enabled yet
    virtual_budget_usd: Amount = 5000.0
    paper_order_verification: bool = False


class ConnectionSettings(_Section):
    application: Literal["tws", "gateway"] = "tws"
    host: Text = "127.0.0.1"
    tws_port: Port = 7497
    gateway_port: Port = 4002
    # 0 also receives the orders entered by hand in TWS.
    client_id: Annotated[int, Field(ge=0, le=999999)] = 0
    retry_seconds: Annotated[int, Field(ge=1, le=3600)] = 10

    @field_validator("tws_port", "gateway_port")
    @classmethod
    def not_a_live_port(cls, port: int) -> int:
        if port in LIVE_PORTS:
            raise ValueError(
                f"{port} is an IBKR default port for live trading, "
                "which cannot be enabled yet"
            )
        return port

    @property
    def port(self) -> int:
        """The port of the selected application."""
        return self.tws_port if self.application == "tws" else self.gateway_port


class RiskSettings(_Section):
    risk_per_trade_pct: Percent = 1.0
    daily_loss_limit_pct: Percent = 3.0
    max_open_positions: Annotated[int, Field(ge=1, le=1000)] = 3
    max_position_pct: Percent = 40.0


class FixedRates(_Section):
    per_share_usd: Cost = 0.005
    min_per_order_usd: Cost = 1.00
    max_pct_of_trade: Percent = 1.0


class TieredRates(_Section):
    per_share_usd: Cost = 0.0035
    min_per_order_usd: Cost = 0.35
    max_pct_of_trade: Percent = 1.0


class UsCommissions(_Section):
    fixed: FixedRates = FixedRates()
    tiered: TieredRates = TieredRates()


class CommissionSettings(_Section):
    plan: Literal["fixed", "tiered"] = "fixed"
    cost_warning_pct_of_risk: Percent = 10.0
    us: UsCommissions = UsCommissions()


class CanadaSettings(_Section):
    block_api_orders: bool = True


class DataSettings(_Section):
    folder: Text = "DATA"
    historical: Text = "HISTDATA"

    @property
    def path(self) -> Path:
        """The data folder as a full path. Relative paths start at the project."""
        return PROJECT_ROOT / Path(self.folder).expanduser()

    @property
    def historical_path(self) -> Path:
        """The folder for the historical database."""
        return PROJECT_ROOT / Path(self.historical).expanduser()


class LogSettings(_Section):
    level: Literal["debug", "info", "warning"] = "info"


class ApiSettings(_Section):
    """The backend API (M0-T5). Read at start; the API cannot change these."""

    port: Port = 8000
    web_origins: list[str] = ["http://127.0.0.1:8080", "http://localhost:8080"]

    @field_validator("web_origins")
    @classmethod
    def local_origins(cls, origins: list[str]) -> list[str]:
        for origin in origins:
            match = ORIGIN_PATTERN.fullmatch(origin)
            port = int(match[2][1:]) if match and match[2] else None
            # A browser leaves the default port 80 out of the origin it sends.
            if not match or port == 80 or (port is not None and port > 65535):
                raise ValueError(
                    f"'{origin}' is not accepted. Write an origin of this computer "
                    "such as http://127.0.0.1:8080, with no path or final '/'"
                )
        return origins


class Settings(_Section):
    account: AccountSettings = AccountSettings()
    connection: ConnectionSettings = ConnectionSettings()
    risk: RiskSettings = RiskSettings()
    commissions: CommissionSettings = CommissionSettings()
    canada: CanadaSettings = CanadaSettings()
    data: DataSettings = DataSettings()
    log: LogSettings = LogSettings()
    api: ApiSettings = ApiSettings()


@dataclass(frozen=True)
class SettingsWarning:
    setting: str
    message: str


def check_warnings(settings: Settings) -> list[SettingsWarning]:
    """Warnings for values that are valid but aggressive or risky."""
    risk = settings.risk
    checks = [
        ("risk_per_trade_pct", risk.risk_per_trade_pct,
         WARN_RISK_PER_TRADE_PCT, "Risk per trade", "%"),
        ("daily_loss_limit_pct", risk.daily_loss_limit_pct,
         WARN_DAILY_LOSS_LIMIT_PCT, "Daily loss limit", "%"),
        ("max_open_positions", risk.max_open_positions,
         WARN_MAX_OPEN_POSITIONS, "Maximum open positions", ""),
        ("max_position_pct", risk.max_position_pct,
         WARN_MAX_POSITION_PCT, "Maximum in one position", "%"),
    ]
    warnings = [
        SettingsWarning(
            f"risk.{name}",
            f"{label} is {value:g}{unit}, above the warning limit of {limit:g}{unit}",
        )
        for name, value, limit, label, unit in checks
        if value > limit
    ]
    if not settings.canada.block_api_orders:
        warnings.append(
            SettingsWarning(
                "canada.block_api_orders",
                "The Canadian marketplace block is OFF. Use this only if the "
                "Canadian restriction on API orders does not apply to you",
            )
        )
    if settings.account.paper_order_verification:
        warnings.append(SettingsWarning(
            "account.paper_order_verification",
            "Supervised paper order verification is enabled",
        ))
    return warnings


def parse_settings(values: Any, source: str = "settings") -> Settings:
    """Validate a mapping of settings and fill in the defaults."""
    try:
        return Settings.model_validate({} if values is None else values)
    except ValidationError as error:
        problems = [_describe(item) for item in error.errors()]
        raise SettingsError(source, problems) from None


def _describe(item: dict) -> str:
    name = ".".join(str(part) for part in item["loc"]) or "file"
    kind = item["type"]
    if kind == "extra_forbidden":
        return f"{name}: unknown setting (check the spelling and indentation)"
    if kind in ("model_type", "dict_type"):
        return f"{name}: expected indented 'name: value' lines under it"
    reason = item["msg"].removeprefix("Value error, ").removeprefix("Input ")
    return f"{name}: {reason} (you gave {item['input']!r})"


class _Loader(yaml.SafeLoader):
    """YAML loader that rejects a repeated name instead of keeping the last one."""

    def construct_mapping(self, node, deep=False):
        seen = set()
        for key_node, _ in node.value:
            key = self.construct_object(key_node, deep=True)
            if key in seen:
                raise yaml.constructor.ConstructorError(
                    None, None, f"'{key}' appears twice", key_node.start_mark
                )
            seen.add(key)
        return super().construct_mapping(node, deep=deep)


def load_settings(path: Path = DEFAULT_PATH) -> Settings:
    """Read the settings file. If there is no file, all defaults are used."""
    path = Path(path)
    try:
        # utf-8-sig also accepts the byte order mark some Windows editors add.
        text = path.read_text(encoding="utf-8-sig")
        values = yaml.load(text, Loader=_Loader)
    except FileNotFoundError:
        values = None
    except (OSError, UnicodeError, yaml.YAMLError, TypeError) as error:
        raise SettingsError(str(path), [f"cannot read the file: {error}"]) from None
    return parse_settings(values, str(path))


def save_settings(settings: Settings, path: Path = DEFAULT_PATH) -> None:
    """Write all settings to the file. Comments in an existing file are lost."""
    path = Path(path)
    # Validate again: model_copy(update=...) does not validate.
    checked = parse_settings(settings.model_dump(warnings=False), str(path))
    text = "# Saved by BroTraders. See docs/user/settings.md.\n" + yaml.safe_dump(
        checked.model_dump(), sort_keys=False, allow_unicode=True
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    # Write a temporary file first, so a failure cannot leave half a file.
    handle, temporary = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            file.write(text)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m brotools.common.settings",
        description="Check and show the BroTraders settings.",
    )
    parser.add_argument("--file", type=Path, default=DEFAULT_PATH)
    parser.add_argument(
        "--init",
        action="store_true",
        help="create the settings file from the example, if it does not exist",
    )
    args = parser.parse_args(argv)
    path: Path = args.file

    if args.init:
        try:
            example = EXAMPLE_PATH.read_bytes()
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as file:
                file.write(example)
        except FileExistsError:
            print(f"{path} already exists and was not changed.")
        except OSError as error:
            print(f"Cannot create {path}: {error}", file=sys.stderr)
            return 1
        else:
            print(f"Created {path}")

    try:
        settings = load_settings(path)
    except SettingsError as error:
        print(error, file=sys.stderr)
        return 1

    source = str(path) if path.exists() else f"defaults (no file at {path})"
    print(f"Settings from: {source}\n")
    print(yaml.safe_dump(settings.model_dump(), sort_keys=False, allow_unicode=True))
    print(f"Port in use: {settings.connection.port}")
    print(f"Data folder: {settings.data.path}")
    print(f"Historical database folder: {settings.data.historical_path}")
    warnings = check_warnings(settings)
    print(f"\nWarnings: {len(warnings) or 'none'}")
    for warning in warnings:
        print(f"  - {warning.message}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
