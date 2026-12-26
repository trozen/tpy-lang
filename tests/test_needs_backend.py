"""What `tpyc.testing.needs_backend` accepts as the failure it expects."""

from __future__ import annotations

import pytest

from conftest import PROJECT_ROOT
from tpyc.testing import refusal_problem

pytest_plugins = ["pytester"]

_REFUSAL = "prog.py:3: error: compiling a class is not supported yet"


@pytest.mark.parametrize("output, problem", [
    (f"analyzed 3 modules\nprog.py:1: warning: careful\n{_REFUSAL}\n", None),
    ("", "without the backend's refusal"),
    ("prog.py:1: warning: careful\n", "without the backend's refusal"),
    (f"{_REFUSAL}\n{_REFUSAL}\n", None),
    ("prog.py:3: error: rebinding is not supported yet\n", "error: rebinding"),
    (f"{_REFUSAL}\nprog.py:4: error: no\n", "not the backend's refusal: error: no"),
    (f"Traceback (most recent call last):\n{_REFUSAL}\n", "Traceback"),
])
def test_only_the_refusal_counts(output: str, problem: str | None) -> None:
    found = refusal_problem(output)
    assert found is None if problem is None else problem in found


def test_a_marked_test_must_fail_by_the_refusal(pytester: pytest.Pytester) -> None:
    pytester.makeconftest((PROJECT_ROOT / "conftest.py").read_text())
    pytester.makepyfile(f'''
        import pytest
        from tpyc.testing import needs_backend

        @pytest.fixture
        def refused():
            assert False, {_REFUSAL!r}

        @needs_backend
        def test_refused(capsys):
            print({_REFUSAL!r})
            assert 1 == 0

        @needs_backend
        def test_refused_in_setup(refused): pass

        @needs_backend
        def test_crash(): raise KeyError("boom")

        @needs_backend
        def test_passes(): pass

        @needs_backend
        def test_skips(): pytest.skip("no")
    ''')
    result = pytester.runpytest("-p", "no:xdist", "-p", "no:cacheprovider")
    result.assert_outcomes(xfailed=2, failed=2, skipped=1)
    result.stdout.fnmatch_lines(["*a failure without the backend's refusal*",
                                 "*remove the needs_backend mark*"])
