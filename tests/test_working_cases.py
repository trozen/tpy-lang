"""What `test_case` makes of a case that is right, of one the backend refuses,
and of the two lists that say which is which (tests/working_cases.txt,
tests/lacking_diagnostics.txt)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

import conftest
import test_case as case_runner
from conftest import CompileResult

WARNING = "main.py:1: warning: careful"
LOST = "main.py:2: warning: only the old backend saw this"
REFUSAL = "main.py:1: error: compiling a class is not supported yet"


class _Config:
    def __init__(self, **options: bool) -> None:
        self.options = options

    def getoption(self, name: str) -> bool:
        return self.options.get(name.lstrip("-").replace("-", "_"), False)


@pytest.fixture
def lists(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The two lists, empty, over a tree of cases under `tmp_path`."""
    working, lacking = tmp_path / "working.txt", tmp_path / "lacking.txt"
    working.write_text("")
    lacking.write_text("")
    monkeypatch.setattr(conftest, "WORKING_CASES_FILE", working)
    monkeypatch.setattr(conftest, "LACKING_DIAGNOSTICS_FILE", lacking)
    monkeypatch.setattr(conftest, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(case_runner, "TESTS_DIR", tmp_path)
    monkeypatch.setattr(case_runner, "UPDATE_EXPECTED", False)
    return tmp_path


def _run(root: Path, monkeypatch: pytest.MonkeyPatch, result: CompileResult, *,
         name: str = "cases/g/one", diag: str = "", src: str = "x = 1\n",
         **options: bool) -> list[tuple[str, str]]:
    """`test_case` over a case whose compile gives `result`; the properties it
    put on its report."""
    case_dir = root / name
    (case_dir / "src").mkdir(parents=True)
    (case_dir / "expected").mkdir()
    main_src = case_dir / "src" / "main.py"
    main_src.write_text(src)
    if diag:
        (case_dir / "expected" / "diag.txt").write_text(diag)
    monkeypatch.setattr(case_runner, "compile_for_case", lambda *a, **k: result)
    request = SimpleNamespace(config=_Config(**options),
                              node=SimpleNamespace(user_properties=[], name=name))
    case_runner.test_case(case_dir, main_src, request)
    return request.node.user_properties


def _refused(diagnostics: str = "", **kwargs) -> CompileResult:
    return CompileResult(success=False, diagnostics=diagnostics, refusal=REFUSAL, **kwargs)


def test_the_lists_are_sorted_disjoint_and_name_existing_cases() -> None:
    cases = {name for name, *_ in conftest.discover_cases()}
    working = conftest.WORKING_CASES_FILE.read_text().splitlines()
    lacking = conftest.read_lacking_diagnostics()
    for names in (working, list(lacking)):
        assert names == sorted(set(names))
        assert not set(names) - cases, sorted(set(names) - cases)
    assert not set(working) & lacking.keys()
    assert all(lacking.values()), [name for name, lines in lacking.items() if not lines]


def test_a_refused_case_with_its_diagnostics_is_not_yet_working(lists, monkeypatch) -> None:
    with pytest.raises(pytest.xfail.Exception, match="not yet working"):
        _run(lists, monkeypatch, _refused(WARNING + "\n"), diag=WARNING + "\n",
             src="x = 1  # tpyc: warning(/careful/)\n")


@pytest.mark.parametrize("today, diag, lacking", [
    ("", WARNING, []),
    (WARNING, "", []),
    (WARNING.replace("careful", "beware"), WARNING, []),
    # One line more, one line less than listed, and an entry whose line is back.
    ("", f"{WARNING}\n{LOST}", [LOST]),
    (WARNING, f"{WARNING}\n{LOST}", [WARNING, LOST]),
    (f"{WARNING}\n{LOST}", f"{WARNING}\n{LOST}", [LOST]),
    # An entry of a line diag.txt does not hold.
    (WARNING, WARNING, [LOST]),
])
def test_a_refused_case_with_other_diagnostics_fails(
        lists, monkeypatch, today: str, diag: str, lacking: list[str]) -> None:
    if lacking:
        conftest.LACKING_DIAGNOSTICS_FILE.write_text(
            "\n    ".join(["cases/g/one", *lacking]) + "\n")
    with pytest.raises(pytest.fail.Exception, match="diagnostics differ|not a line of"):
        _run(lists, monkeypatch, _refused(today and today + "\n"), diag=diag and diag + "\n")


def test_listed_lacking_diagnostics_are_expected(lists, monkeypatch) -> None:
    conftest.LACKING_DIAGNOSTICS_FILE.write_text(f"cases/g/one\n    {LOST}\n")
    with pytest.raises(pytest.xfail.Exception):
        _run(lists, monkeypatch, _refused(WARNING + "\n"), diag=f"{WARNING}\n{LOST}\n",
             src="x = 1  # tpyc: warning(/careful/)\ny = 2  # tpyc: warning(/old backend/)\n")


STOP = "main.py:3: error: no such overload"


def test_a_case_listed_to_stop_at_another_error_is_not_yet_working(lists, monkeypatch) -> None:
    stopped = CompileResult(success=False, diagnostics=STOP + "\n")
    # A line the compile did not come to is lacking like any other.
    conftest.LACKING_DIAGNOSTICS_FILE.write_text(f"cases/g/one\n    + {STOP}\n")
    with pytest.raises(pytest.fail.Exception, match="diagnostics differ"):
        _run(lists, monkeypatch, stopped, diag=WARNING + "\n")
    conftest.LACKING_DIAGNOSTICS_FILE.write_text(f"cases/g/three\n    {WARNING}\n    + {STOP}\n")
    with pytest.raises(pytest.xfail.Exception):
        _run(lists, monkeypatch, stopped, name="cases/g/three", diag=WARNING + "\n")
    # The entry holds for its own case alone.
    with pytest.raises(pytest.fail.Exception, match="Diagnostics"):
        _run(lists, monkeypatch, stopped, name="cases/g/two")


def test_a_diagnostic_given_for_now_must_still_be_given(lists, monkeypatch) -> None:
    conftest.LACKING_DIAGNOSTICS_FILE.write_text(f"cases/g/one\n    + {LOST}\n")
    with pytest.raises(pytest.fail.Exception, match="no longer given"):
        _run(lists, monkeypatch, _refused(), name="cases/g/one")
    conftest.LACKING_DIAGNOSTICS_FILE.write_text(f"cases/g/two\n    + {LOST}\n")
    with pytest.raises(pytest.xfail.Exception):
        _run(lists, monkeypatch, _refused(LOST + "\n"), name="cases/g/two")


def test_a_refused_case_with_a_wrong_annotation_fails(lists, monkeypatch) -> None:
    with pytest.raises(pytest.fail.Exception, match="careful"):
        _run(lists, monkeypatch, _refused(), src="x = 1  # tpyc: warning(/careful/)\n")
    with pytest.raises(pytest.fail.Exception, match="wrong type"):
        _run(lists, monkeypatch, _refused(annotation_errors=["wrong type"]), name="cases/g/two")


def test_a_refused_case_must_not_be_listed_as_working(lists, monkeypatch) -> None:
    conftest.WORKING_CASES_FILE.write_text("cases/g/one\n")
    with pytest.raises(pytest.fail.Exception, match="refuses a listed case"):
        _run(lists, monkeypatch, _refused())


def test_update_mode_writes_nothing_for_a_refused_case(lists, monkeypatch) -> None:
    monkeypatch.setattr(case_runner, "UPDATE_EXPECTED", True)
    with pytest.raises(pytest.fail.Exception, match="Nothing to regenerate"):
        _run(lists, monkeypatch, _refused(WARNING + "\n"), diag=WARNING + "\n")
    assert (lists / "cases/g/one/expected/diag.txt").read_text() == WARNING + "\n"


def test_another_error_is_no_refusal(lists, monkeypatch) -> None:
    error = "main.py:1: error: boom\n"
    with pytest.raises(pytest.fail.Exception, match="Diagnostics"):
        _run(lists, monkeypatch, CompileResult(success=False, diagnostics=error))


_REJECTED = "main.py:1: error: no\n"


def _rejected(lists, monkeypatch, **options: bool) -> list[tuple[str, str]]:
    return _run(lists, monkeypatch, CompileResult(success=False, diagnostics=_REJECTED),
                name="cases/g/error_one", diag=_REJECTED,
                src="x = 1  # tpyc: error(/no/)\n", **options)


def test_a_right_case_is_listed_or_fails(lists, monkeypatch) -> None:
    with pytest.raises(pytest.fail.Exception, match="add it"):
        _rejected(lists, monkeypatch)
    conftest.WORKING_CASES_FILE.write_text("cases/g/error_two\n")
    assert _run(lists, monkeypatch, CompileResult(success=False, diagnostics=_REJECTED),
                name="cases/g/error_two", diag=_REJECTED,
                src="x = 1  # tpyc: error(/no/)\n") == [("case_verdict", conftest.RIGHT)]


def test_a_right_case_is_not_added_beside_a_lacking_entry(lists, monkeypatch) -> None:
    conftest.LACKING_DIAGNOSTICS_FILE.write_text(f"cases/g/error_one\n    {LOST}\n")
    with pytest.raises(pytest.fail.Exception, match="remove its entry"):
        _rejected(lists, monkeypatch, add_working_cases=True)


@pytest.mark.parametrize("unchecked", ["no_exec", "build_only", "no_cpy", "cross"])
def test_adding_a_case_that_compiles_needs_its_run(
        lists, monkeypatch, unchecked: str) -> None:
    monkeypatch.setattr(conftest, "exec_is_cross", lambda: unchecked == "cross")
    config = _Config(add_working_cases=True, **{unchecked: True})
    assert "rerun without" in conftest.unlisted_right_case_problem(config, "cases/g/one")
    assert conftest.unlisted_right_case_problem(config, "cases/g/error_one") is None
    monkeypatch.setattr(conftest, "exec_is_cross", lambda: False)
    assert conftest.unlisted_right_case_problem(
        _Config(add_working_cases=True), "cases/g/one") is None


def test_adding_lists_the_right_cases_that_passed(lists) -> None:
    conftest.WORKING_CASES_FILE.write_text("cases/a/one\ncases/b/two\n")

    def report(case: str, verdict: str) -> SimpleNamespace:
        return SimpleNamespace(nodeid=f"tests/test_case.py::test_case[{case}]",
                               user_properties=[("case_verdict", verdict)])

    reporter = SimpleNamespace(stats={
        "passed": [report("cases/a/zero", conftest.RIGHT),
                   SimpleNamespace(nodeid="tests/test_x.py::test_y[cases/a/x]", user_properties=[])],
        "xfailed": [report("cases/a/bad", conftest.NOT_YET_WORKING)],
        "failed": [report("cases/b/two", conftest.RIGHT)]})
    conftest._add_working_cases(SimpleNamespace(
        pluginmanager=SimpleNamespace(get_plugin=lambda name: reporter)))
    # The failing `b/two` stays listed.
    assert conftest.WORKING_CASES_FILE.read_text() == "cases/a/one\ncases/a/zero\ncases/b/two\n"
