"""Float `a * b + c` rounds twice, as CPython does, in a release build.

The case harness builds at -O0, where g++ never fuses the two operations, so
a snippet case cannot see a missing `-ffp-contract=off`; this builds through
the CLI at its default optimization level. Every operand comes from stdin:
constants would be folded, and folding never fuses.
"""

import os
import platform
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import CPP_CONFIG, exec_is_cross
from tpyc.testing import needs_backend

PROG = """\
from tpy import float32

def one_expression(a: float, b: float, c: float) -> float:
    return a * b + c

def two_statements(a: float, b: float, c: float) -> float:
    product = a * b
    return product + c

def accumulate(xs: list[float], ys: list[float]) -> float:
    total = 0.0
    for i in range(len(xs)):
        total += xs[i] * ys[i]
    return total

def single_precision(a: float32, b: float32, c: float32) -> float32:
    return a * b + c

def main() -> None:
    a = float(input())
    b = float(input())
    c = float(input())
    print("one_expression", one_expression(a, b, c))
    print("two_statements", two_statements(a, b, c))
    print("accumulate", accumulate([c, a], [1.0, b]))
    print("single_precision", single_precision(float32(a), float32(b), float32(c)))

main()
"""

# The product rounds to exactly 1.0, so rounding it before the add gives 0.0;
# a fused operation keeps the product's low bits. True in both widths.
OPERANDS = "0.1\n10.0\n-1.0\n"
SHAPES = ("one_expression", "two_statements", "accumulate", "single_precision")


def _x86() -> bool:
    return platform.machine() in ("x86_64", "AMD64")


def _host_cpu_has_fma() -> bool:
    try:
        return " fma " in Path("/proc/cpuinfo").read_text()
    except OSError:
        return False


def _cxx() -> str:
    """The session's compiler as a `$CXX` value, without a contraction
    setting, so that the CLI has to add its own."""
    words = [word for word in CPP_CONFIG.compiler
             if not word.startswith("-ffp-contract")]
    # Baseline x86-64 has no fused instruction, so nothing there could fail.
    if _x86():
        words.append("-mfma")
    return " ".join(words)


def _results(stdout: str) -> dict[str, str]:
    return dict(line.split() for line in stdout.splitlines())


@pytest.fixture(scope="module")
def results(tmp_path_factory, request) -> tuple[dict[str, str], dict[str, str]]:
    """(TPy's, CPython's) printed result per shape."""
    if (exec_is_cross() or request.config.getoption("--build-only")
            or request.config.getoption("--no-exec")):
        pytest.skip("compares the output of a host-runnable binary")
    if _x86() and not _host_cpu_has_fma():
        pytest.skip("this CPU is not known to have a fused instruction")
    work = tmp_path_factory.mktemp("fp_contract")
    (work / "prog.py").write_text(PROG)
    run = {"cwd": work, "input": OPERANDS, "capture_output": True, "text": True,
           "timeout": 600}
    compiled = subprocess.run(
        [sys.executable, "-m", "tpyc", "--no-pch", "prog.py", "-x"],
        env={**os.environ, "CXX": _cxx(), "CCACHE_BASEDIR": str(work)}, **run)
    assert compiled.returncode == 0, compiled.stderr
    cpython = subprocess.run([sys.executable, "prog.py"], **run)
    assert cpython.returncode == 0, cpython.stderr
    return _results(compiled.stdout), _results(cpython.stdout)


@needs_backend
@pytest.mark.parametrize("shape", SHAPES)
def test_release_build_rounds_the_product_like_cpython(results, shape: str) -> None:
    compiled, cpython = results
    assert compiled[shape] == cpython[shape]
