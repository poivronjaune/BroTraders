"""M0-T1: Git ignore rules must not hide source code."""

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

pytestmark = pytest.mark.skipif(
    shutil.which("git") is None or not (ROOT / ".git").exists(),
    reason="needs a Git clone (not a ZIP download)",
)


def git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args], cwd=ROOT, capture_output=True, text=True, check=False
    )


def test_data_package_is_tracked():
    result = git("ls-files", "--error-unmatch", "src/brotools/data/__init__.py")
    assert result.returncode == 0, result.stderr


def test_settings_template_is_tracked():
    result = git("ls-files", "--error-unmatch", "config/settings-example.yaml")
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    "path",
    ["src/brotools/data/new_module.py", "tests/data/test_new.py"],
)
def test_new_data_files_are_not_ignored(path):
    # core.ignorecase=true reproduces Windows, where "DATA/" also matches "data/".
    result = git("-c", "core.ignorecase=true", "check-ignore", "--no-index", path)
    assert result.returncode == 1, f"{path} is ignored by Git"


@pytest.mark.parametrize(
    "path",
    ["DATA/prices.csv", "LOGS/app.txt", "config/settings.yaml"],
)
def test_local_files_are_ignored(path):
    result = git("check-ignore", "--no-index", path)
    assert result.returncode == 0, f"{path} should be ignored by Git"
