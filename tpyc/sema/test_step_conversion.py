"""A `for` head whose variable is wider than the numbers it iterates says so
(`TpyForEach.step_conversion`), however the variable got its type: nothing in
the generated C++ shows it, since C++ widens by itself."""

from __future__ import annotations

import pytest

from ..parse import TpyForEach, TpyStmt
from ..parse.nodes import walk_body_stmts
from ..thir.testutil import _compile, _entry

PROGRAM = """\
from typing import Iterator, overload
from tpy import int8, int32, int64, uint32, float32

def declared(k: int32) -> int64:
    b: int64 = 0
    for b in range(k):  # int32 -> int64
        pass
    return b

def declared_unread(k: int32) -> None:
    b: int64 = 0
    print(b)
    for b in range(k):  # int32 -> int64
        print(b)

def parameter(k: int32, b: int64) -> int64:
    for b in range(k):  # int32 -> int64
        pass
    return b

def to_float(k: int32) -> float:
    b: float = 0.5
    for b in range(k):  # int32 -> float
        pass
    return b

def to_int(k: int32) -> int:
    b: int = 0
    for b in range(k):  # int32 -> int
        pass
    return b

def elements(us: list[uint32], fs: list[float32]) -> float:
    b: int64 = 0
    for b in us:  # uint32 -> int64
        pass
    f: float = 0.0
    for f in fs:  # float32 -> float
        pass
    return f

def literals() -> int64:
    b: int64 = 0
    for b in [1, 2]:  # int32 -> int64
        pass
    return b

def generator(k: int32) -> Iterator[int64]:
    b: int64 = 0
    for b in range(k):  # int32 -> int64
        yield b

def outer_variable(k: int32) -> int64:
    b: int64 = 0
    def fill() -> None:
        nonlocal b
        for b in range(k):  # int32 -> int64
            pass
    fill()
    return b

def widened_later(k: int32, n: int64) -> int64:
    x = 0
    for x in range(k):  # int32 -> int64
        pass
    print(x)
    x = n
    return x

def widened_by_a_second_loop(k: int32, n: int64) -> int64:
    x = 0
    for x in range(k):  # int32 -> int64
        pass
    for x in range(n):  # none
        pass
    return x

def bound_in_an_earlier_body(k: int32, n: int64) -> int64:
    for i in range(2):  # none
        x = n
    for x in range(k):  # int32 -> int64
        pass
    return x

def list_stays(n: int32) -> int64:
    b: int64 = 0
    xs = [1, 2]
    for b in xs:  # int32 -> int64
        pass
    xs.append(n)
    return b

def list_widens(n: int64) -> None:
    b: int64 = 0
    xs = [1]
    for b in xs:  # none
        pass
    xs.append(n)

def own_widened_by_its_body(xs: list[int32], k: int32, n: int64) -> int64:
    t: int64 = 0
    for x in xs:  # int32 -> int64
        x = n
        t += x
    for y in range(k):  # int32 -> int64
        y = y + n
        t += y
    return t

def own_read_after(k: int32, n: int64) -> int64:
    for x in [k, k]:  # int32 -> int64
        print(x)
        x = n
    print(x)
    return x

def equal(k: int32, xs: list[str], ps: list[tuple[int32, int32]]) -> int32:
    b: int32 = 0
    for b in range(k):  # none
        pass
    s: str = ""
    for s in xs:  # none
        pass
    for p in ps:  # none
        print(p[0])
    for i in range(k):  # none
        print(i)
    return b

@overload
def copies(k: int32) -> int32: ...
@overload
def copies(k: int64) -> int64: ...
def copies(k: int32 | int64) -> int32 | int64:
    b: int64 = 0
    for b in range(k):  # int32 -> int64, none
        pass
    return k

class Counter:
    n: int64
    def __init__(self, k: int32):
        b: int64 = 0
        for b in range(k):  # int32 -> int64
            pass
        self.n = b

class Ticks:
    def __aiter__(self) -> "Ticks":
        return self
    async def __anext__(self) -> int32:
        raise StopAsyncIteration

async def awaited(t: Ticks) -> int64:
    b: int64 = 0
    async for b in t:  # int32 -> int64
        pass
    return b

g: int64 = 0
for g in range(2):  # int32 -> int64
    pass
"""


def _recorded(program: str, default_int: str = "int32") -> dict[int, str]:
    """By line of each scalar head: what its loop records."""
    _, modules = _compile(program, default_int=default_int)
    ast = _entry(modules).ast
    # A body analyzed once per overload has a head per copy on one line.
    found: dict[int, set[str]] = {}

    def visit(s: TpyStmt) -> None:
        if isinstance(s, TpyForEach):
            step = s.step_conversion
            found.setdefault(s.loc.line, set()).add(
                f"{step.actual} -> {step.expected}" if step else "none")
    for body in (ast.top_level_stmts, *(
            f.body for f in (*ast.functions,
                             *(m for r in ast.records for m in r.methods)))):
        walk_body_stmts(body, lambda _: None, visit, nested_defs=True)
    return {line: ", ".join(sorted(steps)) for line, steps in found.items()}


def test_each_head_records_the_conversion_of_its_steps() -> None:
    written = {n: line.rsplit("# ", 1)[1]
               for n, line in enumerate(PROGRAM.splitlines(), 1)
               if "for " in line and "# " in line}
    assert _recorded(PROGRAM) == written


@pytest.mark.parametrize("default_int, step", [
    ("int64", "int64 -> int"), ("BigInt", "none")])
def test_a_written_number_steps_at_the_default_int(default_int: str, step: str
                                                  ) -> None:
    program = """\
def f() -> int:
    b: int = 0
    for b in [1, 2]:
        pass
    return b
print(f())
"""
    assert _recorded(program, default_int) == {3: step}
