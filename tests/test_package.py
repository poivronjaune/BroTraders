"""M0-T1: every package imports and the version is consistent."""

import importlib
import sys
import tomllib
from pathlib import Path

import pytest

import brotools

ROOT = Path(__file__).resolve().parents[1]

PACKAGES = [
    "api",
    "backtest",
    "broker",
    "calendar",
    "common",
    "data",
    "journal",
    "portfolio",
    "risk",
    "scanner",
    "strategy",
    "trading",
]


def project_version() -> str:
    with (ROOT / "pyproject.toml").open("rb") as file:
        return tomllib.load(file)["project"]["version"]


def test_python_version():
    assert sys.version_info[:2] == (3, 13)


@pytest.mark.parametrize("name", PACKAGES)
def test_package_imports(name):
    module = importlib.import_module(f"brotools.{name}")
    assert module.__doc__


def test_no_package_is_missing_from_the_list():
    source = ROOT / "src" / "brotools"
    found = sorted(path.parent.name for path in source.glob("*/__init__.py"))
    assert found == PACKAGES


def test_version_matches_pyproject():
    # A failure here after an update means the project must be reinstalled:
    # python -m pip install --no-deps -e .
    assert brotools.__version__ == project_version()


def test_version_format():
    parts = brotools.__version__.split(".")
    assert len(parts) == 3
    assert all(part.isdigit() for part in parts)


def test_ib_async_imports():
    assert importlib.import_module("ib_async").IB
