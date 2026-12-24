"""The check of `copy_verdict.py`, pinned on its refusing side: a case that
passes shows only that the record and the C++ agree."""
import re
from pathlib import Path

import pytest

import conftest
import copy_verdict
from copy_verdict import Direction, Finding, Known
from tpyc.compiler import Compiler, activate_compiler
from tpyc.sema.takings import Answer

REPO = Path(__file__).resolve().parents[1]

SOURCE = """\
from tpy import Own, copy, int32
class P:
    v: int32
    def __init__(self, v: int32) -> None:
        self.v = v
class H:
    p: P
    def __init__(self, p: Own[P]) -> None:
        self.p = p
def keep(a: Own[P], b: Own[P]) -> Own[H]:
    b.v = 2
    return H(a)
def main() -> None:
    p = P(1)
    h = H(P(0))
    h.p = p
    h.p = copy(p)
    keep(p, P(2))
    q = P(3)
    h.p = q
    print(p.v)
main()
"""
COPIED_STORE, MOVED_STORE, COPIED_ARGUMENT = 16, 20, 18


def _program(tmp_path, source=SOURCE):
    path = tmp_path / "main.py"
    path.write_text(source)
    compiler = Compiler(path, default_int="int32",
                        lib_dirs=list(conftest.DEFAULT_LIB_DIRS))
    entry = [m for m in compiler.compile() if m.is_entry_point]
    with copy_verdict.recording():
        emission = compiler.emit_program(
            entry, conftest.TEST_CODEGEN_OPTIONS, keep=lambda m: True)
    return compiler, emission.modules[0]


def _check(compiler, emitted) -> list[tuple[int | None, str]]:
    with activate_compiler(compiler):
        return [(f.line, f.direction.value) for f in copy_verdict.check_module(
            emitted.compiled, emitted.lowered)]


def _entry(emitted, line):
    """The first entry whose value stands on `line`: its roles and role."""
    for _holder, roles in emitted.compiled.ast.takings.items():
        for role, taking in roles.items():
            if taking.source is not None and taking.source.loc.line == line:
                return roles, role
    raise AssertionError(f"no entry on line {line}")


def _answer(roles, role, **change):
    ((path, part),) = roles[role].answers
    roles[role] = roles[role]._replace(
        answers=((path, part._replace(**change)),))


def test_each_wrong_entry_is_a_finding(tmp_path):
    compiler, emitted = _program(tmp_path)
    assert _check(compiler, emitted) == []

    for line, wrong, direction in (
            (MOVED_STORE, Answer.COPIED, "missing"),
            (COPIED_STORE, Answer.MOVED, "extra"),
            # Its warning still prints.
            (COPIED_ARGUMENT, Answer.MOVED, "extra")):
        roles, role = _entry(emitted, line)
        saved = roles[role]
        _answer(roles, role, answer=wrong)
        assert _check(compiler, emitted) == [(line, direction)]
        roles[role] = saved._replace(answers=())
        assert _check(compiler, emitted) == (
            [] if line == MOVED_STORE else [(line, "extra")])
        roles[role] = saved

    roles, role = _entry(emitted, COPIED_STORE)
    saved = roles.pop(role)
    assert _check(compiler, emitted) == [(COPIED_STORE, "unplaced")]
    roles[role] = saved

    roles, role = _entry(emitted, COPIED_ARGUMENT)
    assert role == ("param", 0)
    saved = dict(roles)
    roles["param", 1] = roles.pop(role)
    assert _check(compiler, emitted) == [
        (COPIED_ARGUMENT, "unplaced"), (COPIED_ARGUMENT, "missing")]
    # The two arguments of one call, exchanged.
    roles["param", 0] = saved["param", 1]
    assert sorted(_check(compiler, emitted)) == [
        (COPIED_ARGUMENT, "extra"), (COPIED_ARGUMENT, "missing")]
    roles.update(saved)
    assert _check(compiler, emitted) == []


FRESH_COPY = """\
from tpy import Own, copy, int32
class Hooked:
    v: int32
    def __init__(self, v: int32) -> None:
        self.v = v
    def __copy__(self) -> Own["Hooked"]:
        return Hooked(self.v)
class P:
    v: FIELD
    def __init__(self) -> None:
        self.v = FIELD(1)
def mixed(p: P) -> tuple[Own[P], P]:
    return P(), p
def main() -> None:
    p = P()
    xs = [copy(mixed(p))]
    print(len(xs))
main()
"""


@pytest.mark.parametrize("field, found", [
    ("int32", []), ("Hooked", [(16, "missing")])])
def test_an_unmade_copy_of_a_new_value_shows_only_through_a_hook(
        tmp_path, field, found):
    compiler, emitted = _program(tmp_path, FRESH_COPY.replace("FIELD", field))
    assert _check(compiler, emitted) == found


WRITTEN_COPY = """\
from typing import Iterator
from tpy import Own, copy, int32
class P:
    v: int32
    def __init__(self, v: int32) -> None:
        self.v = v
class Bag:
    ps: list[P]
    def __init__(self) -> None:
        self.ps = [P(1)]
    def __iter__(self) -> Iterator[P]:
        return iter(self.ps)
class H:
    p: P
    pair: tuple[int32, P]
    def __init__(self) -> None:
        self.p = P(0)
        self.pair = (0, P(0))
def main() -> None:
    bag = Bag()
    xs = list(copy(bag))
    p = P(2)
    h = H()
    h.p = (q := copy(p))
    h.p = P(3) if q.v == 1 else copy(p)
    h.pair = (1, p if len(xs) == 1 else q)
    print(len(xs), p.v, q.v)
main()
"""


def test_a_written_copy_accounts_for_one_copy(tmp_path):
    compiler, emitted = _program(tmp_path, WRITTEN_COPY)
    assert _check(compiler, emitted) == []
    # Of the elements of the copied bag, each copied once more.
    roles, role = _entry(emitted, 21)
    _answer(roles, role, answer=Answer.NEW)
    assert _check(compiler, emitted) == [(21, "extra")]


def test_a_copy_without_words_is_a_finding(tmp_path):
    compiler, emitted = _program(tmp_path)
    ctx = emitted.compiled.analyzer.ctx
    silenced = [d for d in ctx.diagnostics if d.loc.line == COPIED_STORE]
    assert silenced
    for diag in silenced:
        ctx.diagnostics.remove(diag)
    assert _check(compiler, emitted) == [(COPIED_STORE, "silent")]


CLOSURES = """\
from typing import Callable
from tpy import Fn, Own, int32
class P:
    v: int32
    def __init__(self, v: int32) -> None:
        self.v = v
def lend(f: Fn[[], int32]) -> int32:
    return f()
def keep(f: Callable[[], int32]) -> int32:
    return f()
def moved() -> Callable[[], int32]:
    p = P(1)
    def get() -> int32:
        return p.v
    return get
def main() -> None:
    p = P(1)
    print(lend(lambda: p.v))
    print(keep(lambda: p.v))
    t = (p, P(2))
    print(keep(lambda: t[0].v))
    print(moved()())
main()
"""
MOVED_IN, SHARED, COPIED, MAY_COPY = 13, 18, 19, 21


def test_a_capture_is_held_against_the_capture_list(tmp_path):
    compiler, emitted = _program(tmp_path, CLOSURES)
    takings = emitted.compiled.ast.takings
    by_line = {closure.loc.line: roles for closure, roles in takings.items()
               for kind, _name in roles if kind == "capture"}
    assert sorted(by_line) == [MOVED_IN, SHARED, COPIED, MAY_COPY]
    assert _check(compiler, emitted) == []
    for line, answer, hedged, found in (
            (SHARED, Answer.COPIED, False, ["missing"]),
            # Nothing was printed for it.
            (SHARED, Answer.COPIED, True, ["silent"]),
            (MOVED_IN, Answer.COPIED, False, ["missing"]),
            (COPIED, Answer.SHARED, False, ["extra"]),
            (COPIED, Answer.MOVED, False, ["extra"]),
            (COPIED, Answer.COPIED, True, [])):
        roles = by_line[line]
        [(role, right)] = roles.items()
        _answer(roles, role, answer=answer, hedged=hedged)
        assert _check(compiler, emitted) == [(line, f) for f in found]
        roles[role] = right
    [(role, right)] = by_line[MAY_COPY].items()
    assert all(part.hedged for _path, part in right.answers)


def test_every_compiled_case_is_checked(tmp_path):
    # The case harness calls the check; no passing case would show it did not.
    src = tmp_path / "case" / "src"
    src.mkdir(parents=True)
    (src / "main.py").write_text(SOURCE.replace(
        "    h.p = p\n", "    h.p = p  # tpyc: copy_gap(a-bug, extra, x)\n"))
    req = conftest.case_request(src / "main.py", tmp_path / "case" / "__tpyc__")
    compiler = Compiler(req.src_file, default_int=req.default_int,
                        lib_dirs=list(conftest.DEFAULT_LIB_DIRS))
    result = conftest.compile_case(compiler, compiler.compile, req)
    assert result.success, result.diagnostics
    (error,) = result.annotation_errors
    assert "drop the annotation" in error


GAP = "a = b  # tpyc: copy_gap(some-bug, extra, T.value at 0)\nc = d  # why\n"
COPIES = Finding(1, Direction.EXTRA, "T.value at 0", "C++ copies")
UNPLACED = Finding(2, Direction.UNPLACED, "P for no place", "no place")
KNOWN = Known("a-bug", "unplaced", "P for no place", "g/c", "main", "c = d")


def _judge(findings, known=(), source=GAP):
    return copy_verdict.judge(findings, "g/c", "main", source, list(known))


def test_a_gap_covers_one_finding_and_goes_stale():
    assert _judge([COPIES]) == []
    assert "drop the annotation" in _judge([])[0]
    assert len(_judge([COPIES, COPIES])) == 1
    # One in code no source line holds.
    assert len(_judge([COPIES, COPIES._replace(line=None)])) == 1
    for change in ({"direction": Direction.MISSING}, {"what": "T.value"},
                   {"line": 2}):
        # The finding itself, and the annotation nothing answers.
        assert len(_judge([COPIES._replace(**change)])) == 2


def test_a_known_line_covers_one_finding_and_goes_stale():
    known = [KNOWN, KNOWN._replace(case="g/else")]
    assert _judge([COPIES, UNPLACED], known) == []
    assert "drop the line" in _judge([COPIES], known)[0]
    assert len(_judge([COPIES, UNPLACED, UNPLACED], known)) == 1
    assert _judge([COPIES, UNPLACED, UNPLACED], [KNOWN, *known]) == []
    assert len(_judge([COPIES, UNPLACED._replace(
        direction=Direction.EXTRA)], known)) == 2


def test_a_known_line_of_a_module_no_longer_compiled_is_stale(
        tmp_path, monkeypatch):
    listed = tmp_path / "known.txt"
    listed.write_text(f"{KNOWN._replace(module='gone')}\n")
    monkeypatch.setattr(copy_verdict, "KNOWN_FILE", listed)
    compiler, emitted = _program(tmp_path)
    with activate_compiler(compiler):
        assert "drop the line" in copy_verdict.check_emission(
            [emitted], "g/c")[0]
        assert copy_verdict.check_emission([emitted], "g/else") == []


def test_a_known_line_round_trips():
    line = KNOWN._replace(source="f(a | b) or g || h")
    assert copy_verdict.read_known(f"# why\n\n{line}\n") == [line]


def test_a_gap_in_an_error_case_is_refused(tmp_path):
    (tmp_path / "main.py").write_text(
        "a = 1  # tpyc: copy_gap(b, extra, x)\nb = 2  # tpyc: error(/x/)\n")
    (problem,) = conftest.error_case_annotation_problems(tmp_path)
    assert "main.py:1" in problem


def test_what_is_known_is_filed():
    filed = set(re.findall(r"^- \*\*.+?\*\* \[`([^`]+)`\]",
                           (REPO / "BUGS.md").read_text(encoding="utf-8"),
                           re.MULTILINE))
    known = copy_verdict.read_known(
        copy_verdict.KNOWN_FILE.read_text(encoding="utf-8"))
    named = {(k.slug, str(k)) for k in known
             if (k.slug, k.direction) != ("-", "unknown")}
    for path in conftest.CASES_DIR.rglob("*.py"):
        named |= {(slug, f"{path}:{line}") for line, slug, *_at in
                  copy_verdict.parse_gaps(path.read_text(encoding="utf-8"))}
    assert sorted(at for slug, at in named if slug not in filed) == []
    # A renamed or removed case leaves its lines behind.
    assert [str(k) for k in known
            if not (conftest.CASES_DIR / k.case / "src").is_dir()] == []


def test_the_callees_nothing_is_known_of_only_shrink():
    known = copy_verdict.read_known(
        copy_verdict.KNOWN_FILE.read_text(encoding="utf-8"))
    assert sum(k.slug == "-" for k in known) <= 40
