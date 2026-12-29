"""Each package under `packages/` passes its tests in an environment that holds
only what it declares, so an import it does not declare fails."""

import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
PACKAGES = {p.parent.name: tomllib.loads(p.read_text())["project"]["dependencies"]
            for p in sorted((REPO_ROOT / "packages").glob("*/pyproject.toml"))}

pytestmark = pytest.mark.skipif(shutil.which("uv") is None, reason="uv not on PATH")


def _alone(package: str, *command: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["uv", "run", "--project", str(REPO_ROOT), "--isolated", "--package", package,
         "--with", "pytest", "--with", "pytest-xdist", *command],
        cwd=cwd, capture_output=True, text=True, timeout=900)


@pytest.mark.parametrize("package", PACKAGES)
def test_package_passes_alone(package: str) -> None:
    run = _alone(package, "pytest", f"packages/{package}", "--import-mode=importlib",
                 "-p", "no:cacheprovider", "-n", "4", cwd=REPO_ROOT)
    assert run.returncode == 0, run.stdout + run.stderr


@pytest.mark.parametrize("package", [p for p, uses in PACKAGES.items() if "tpy-lang" not in uses])
def test_the_compiler_is_not_there(package: str, tmp_path: Path) -> None:
    """Else the test above would say nothing."""
    run = _alone(package, "python", "-c", f"import {package}, tpyc", cwd=tmp_path)
    assert "No module named 'tpyc'" in run.stderr, run.stdout + run.stderr
