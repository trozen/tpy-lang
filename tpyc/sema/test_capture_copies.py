"""The closure-capture diagnostics that need no C++ build to pin: a
module-level lambda's capture list names a namespace-scope variable, which
the strict test toolchain rejects
(BUGS.md#module-lambda-captures-namespace-variable), so the case corpus
cannot hold one; and the Sync refusals of a lambda that may write its
captured copy, one shape each, which an `error_` case pins only one of; and
the copied-source refusal of a nested def key writing through a callee."""

from __future__ import annotations

import pytest

from ..diagnostics import DiagnosticLevel, SemanticError
from ..thir.testutil import _compile, _entry


def _warnings(source: str) -> list[str]:
    _compiler, modules = _compile(source)
    return [d.message for d in _entry(modules).analyzer.diagnostics
            if d.level is DiagnosticLevel.WARNING]


def test_a_module_lambda_reads_module_storage_in_place() -> None:
    # The lambda reads `mod_p` / `mod_s` themselves, as CPython's does: no
    # copy, cost or rebind warning, whatever the module does to them later.
    warnings = _warnings("""\
from typing import Callable
from tpy import int32
class P:
    def __init__(self, n: int32) -> None:
        self.n = n
mod_p = P(1)
mod_g: Callable[[], int32] = lambda: mod_p.n
mod_p.n = 5
mod_p = P(9)
mod_s = "a"
mod_h: Callable[[], int32] = lambda: len(mod_s)
mod_s = "abc"
mod_fs: list[Callable[[], int32]] = []
for mod_i in range(2):
    mod_fs.append(lambda: mod_i)
print(mod_g(), mod_h(), mod_fs[0]())
""")
    assert not [w for w in warnings if "mod_p" in w or "mod_s" in w], warnings
    # A module-level loop's own variable is a C++ local each lambda copies.
    assert any(w.startswith("'mod_i' is bound again on each iteration;"
                            " the lambda keeps") for w in warnings), warnings


_SYNC_WRITER = """\
from typing import Callable
from tpy import Sync, int32, pure
class P:
    x: int32
    def __init__(self) -> None:
        self.x = 0
@pure
def bump(p: P) -> int32:
    return p.x
def invoke(f: Sync[Callable[[], int32]]) -> int32:
    return f() + f()
def run(writer: Sync[Callable[[P], int32]]) -> None:
    p = P()
    print(invoke(lambda: {call}))
def w(p: P) -> int32:
    return bump(p)
run(w)
"""


@pytest.mark.parametrize("call,callee", [
    # Through another Callable, whose writes no FunctionInfo answers.
    ("writer(p)", "writer"),
])
def test_a_lambda_that_may_write_its_copy_is_not_sync(call: str,
                                                     callee: str) -> None:
    with pytest.raises(SemanticError,
                       match=rf"is not Sync: it holds its own copy of 'p' "
                             rf"and its call to '{callee}' may write it"):
        _compile(_SYNC_WRITER.format(call=call))


_NESTED_KEY = """\
from typing import Iterator
class P:
    v: int
    def __init__(self, v: int) -> None:
        self.v = v
    def bump(self) -> None:
        self.v += 1
def walk(ps: list[P]) -> Iterator[P]:
    for p in ps:
        yield p
def bump(p: P) -> None:
    p.v += 1
def main() -> None:
    xs = [P(4), P(2)]
    def key(p: P) -> int:
        {write}
        return p.v
    print(min(walk(xs), key=key).v)
main()
"""


@pytest.mark.parametrize("write", [
    # through a callee's call edge, which the write record keeps
    "bump(p)",
    # directly, a mark of the body's own
    "p.v += 1",
    # through a method of the parameter: the receiver slot of the edge
    "p.bump()",
])
def test_a_nested_def_key_writing_its_argument_is_refused(write: str) -> None:
    # Over a generator's copied steps a nested def key writing its
    # parameter is refused as a writing key, as its lambda twin is
    # (BUGS.md#minmax-writing-key-over-copying-source-refused).
    with pytest.raises(SemanticError,
                       match=r"key 'key' writes its argument, but 'min' "
                             r"calls it on a copy of each element"):
        _compile(_NESTED_KEY.format(write=write))


def test_a_nested_def_key_reading_its_argument_compiles() -> None:
    _compile(_NESTED_KEY.format(write="print(p.v)"))
