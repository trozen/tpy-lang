"""The work of the backend grows with the size of a program and no faster. Calls of
functions and executed lines are counted, not time: the numbers are the same on every
machine. A loop inside one function is seen by its lines only."""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path
from types import FrameType
from typing import Any

import pytest

from tpyc import backend
from tpyc.compilation_context import activate_compiler
from tpyc.compiler import Compiler

_LIBRARY = Path(__file__).parent / "new_thir" / "lib"

_SAY = """\
T = 0
def say(n: int32) -> int32:
    global T
    T += n
    return n
"""
_NO_TEXT = "from tpy.extern import native\n@native\ndef g(n: int32) -> int32: ...\n"


def _each(n: int, line: str, between: str = "") -> str:
    return between.join(line.replace("$", str(k)) for k in range(n))


def _statements(n: int) -> str:
    return ("def f(n: int32) -> int32:\n" + _each(n, "    x$ = n + $\n    n = x$\n")
            + "    return n\n")


def _bodies(n: int) -> str:
    return "def f(n: int32) -> int32:\n" + _each(n, """\
    if n < $:
        y$ = n
        n = y$ + 1
    while n < 0:
        z$ = n
        n = z$ + 1
""") + "    return n\n"


def _depth(n: int) -> str:
    return "def f(n: int32) -> int32:\n    x = 1\n" + "".join(
        f"{'    ' * (k + 1)}if n < {k}:\n{'    ' * (k + 2)}x = n\n" for k in range(n)
    ) + "    return x\n"


def _loops(n: int) -> str:
    """Each has a variable of its own; every second one changes it."""
    return "def f(n: int32) -> int32:\n" + _each(n, """\
    for i$ in range(n, $, n):
        for j$ in range(i$):
            j$ += i$
            if j$ > $:
                break
""") + "    return n\n"


def _refused(n: int) -> str:
    return f"{_NO_TEXT}def f(n: int32) -> None:\n{_each(n, '    g(1)' + chr(10))}"


def _refused_lowering(n: int) -> str:
    return "def f(n: int32) -> None:\n" + _each(n, "    if n:\n        pass\n")


def _calls_x_globals(n: int) -> str:
    return (_each(n, "G$ = $\n") + "def w() -> int32:\n    global " + _each(n, "G$", ", ")
            + "\n" + _each(n, "    G$ = $\n") + "    return 1\ndef r() -> int32:\n    return 1\n"
            "def f() -> None:\n" + _each(n, "    w() + r()\n    r() + w()\n    G0 + w()\n"))


def _keywords(n: int) -> str:
    """Each argument reads a variable of its own, so what all of them do is large."""
    return (_SAY + _each(n, "G$ = $\n") + "def h(" + _each(n, "a$: int32", ", ")
            + ") -> int32:\n    return a0\ndef f() -> int32:\n    return h("
            + ", ".join(f"a{k}=G{k} + say({k})" for k in reversed(range(n))) + ")\n")


def _nested(n: int) -> str:
    return (_SAY + "def f() -> int32:\n    return " + _each(n, "(T + say($) + ") + "1" + ")" * n
            + "\n")


def _chain(n: int) -> str:
    return (_SAY + "def f(n: int32) -> bool:\n    return "
            + _each(n, "say($) < n < $", " < ") + "\n")


def _sum(n: int) -> str:
    return "def f(n: int32) -> int32:\n    return " + _each(n, "n * $", " + ") + "\n"


def _constants(n: int) -> str:
    return "def f() -> int32:\n    return " + _each(n, "$", " + ") + "\n"


def _elif(n: int) -> str:
    return ("def f(n: int32) -> int32:\n    if n < 0:\n        return 0\n"
            + _each(n, "    elif n < $:\n        return $\n") + "    return n\n")


def _first_set(n: int) -> str:
    """Each variable is first set in an arm, one deeper for the analysis than the last."""
    return ("def f(n: int32) -> int32:\n    if n < 0:\n        return 0\n"
            + _each(n, "    elif n < $:\n        x$ = n\n        return x$\n")
            + _each(n, "    x$ = 2\n") + "    return n\n")


def _functions(n: int) -> str:
    return "def f0(n: int32) -> int32:\n    return n\n" + "".join(
        f"def f{k}(n: int32) -> int32:\n    return f{k - 1}(n) + 1\n" for k in range(1, n))


def _functions_x_globals(n: int) -> str:
    """Each function does what all before it do, and a variable more."""
    return (_each(n, "G$ = $\n") + "def f0(n: int32) -> int32:\n    return n\n" + "".join(
        f"def f{k}(n: int32) -> int32:\n    global G{k}\n    G{k} = n\n"
        f"    return f{k - 1}(n) + 1\n" for k in range(1, n)))


def _int_views(n: int) -> str:
    """Locals that look at one that is stored to again, and at each other."""
    return "def f(n: int) -> int:\n    r = n + 1\n" + _each(n, """\
    x$ = r
    y$ = x$
    r = r + y$
""") + "    return r\n"


def _int_calls(n: int) -> str:
    """Each call may change the variable whose number it is given."""
    return ("G: int = 5\ndef s(n: int) -> int:\n    global G\n    G = n\n    return n\n"
            "def f() -> int:\n    return " + "s(G + " * n + "1" + ")" * n + "\n")


def _int_loops(n: int) -> str:
    return "def f(n: int) -> int:\n" + _each(n, """\
    for i$ in range(n):
        b$ = i$
        n = n + b$
""") + "    return n\n"


def _text_views(n: int) -> str:
    """Each looks at one text for a while, which may be handed over after all of them."""
    return ("def f(s: str, b: bool) -> str:\n    t = s + 'a'\n"
            + _each(n, "    if b:\n        x$ = t\n        print(x$)\n")
            + _each(n, "    u$ = t + 'b'\n") + "    return u0\n")


def _macros(n: int) -> str:
    calls = _each(n, "show($ + T)\nshow('a text')\n")
    return ("from macros import show\nT = 0\n" + calls + "def f(s: str) -> None:\n"
            + _each(n, "    show(s + 'a')\n    show(s)\n"))


_SHOW = """\
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import ast, call_macro
@call_macro
def show(ctx, x):
    names = {"X": ctx.bind(x), "p": ctx.builtin("print")}
    return ast.block(ast.quote("p(X)", names=names))
"""


def _circle(n: int) -> str:
    """Functions that all call each other in the end."""
    return _each(n, "G$ = $\n") + "".join(
        f"def f{k}(n: int32) -> int32:\n    global G{k}\n    G{k} = n\n"
        f"    return f{(k + 1) % n}(n) + 1\n" for k in range(n))


def _module_code(n: int) -> str:
    return _SAY + _each(n, "X$ = say($)\n")


def _modules(n: int) -> str:
    return _each(n, "from m$ import f$\n") + _each(n, "f$(1)\n")


def _work(source: str, folder: Path) -> tuple[int, int]:
    """The calls and the lines that turning the analyzed program into C++ takes."""
    (folder / "prog.py").write_text("from tpy import *\n" + source)
    compiler = Compiler(folder / "prog.py", default_int="int32", lib_dirs=[_LIBRARY])
    modules = compiler.compile()
    calls = lines = 0

    def called(frame: FrameType, event: str, arg: Any) -> None:
        nonlocal calls
        calls += event in ("call", "c_call")
        # Work that doubles with each level would not end.
        assert calls < 10_000_000

    def traced(frame: FrameType, event: str, arg: Any) -> Any:
        nonlocal lines
        lines += event == "line"
        return traced

    def run() -> None:
        try:
            backend.emit(modules, backend.CodeGenOptions(), glue=False)
        except backend.NotSupportedError:
            assert "g(1)" in source or "if n:" in source

    before = sys.getprofile(), sys.gettrace()
    with activate_compiler(compiler):
        try:
            sys.setprofile(called)
            run()  # what is made once and kept is no growth
            calls = 0
            run()
            sys.setprofile(before[0])
            sys.settrace(traced)
            run()
        finally:
            sys.setprofile(before[0])
            sys.settrace(before[1])
    return calls, lines


# Here the answer itself grows faster: the lines of each level are set further in, and
# what a function does is said in full for each one.
_LIMITS = {_depth: 2.04, _first_set: 2.04, _functions_x_globals: 2.12}


@pytest.mark.parametrize("shape, size", [
    (_statements, 40), (_bodies, 25), (_loops, 20), (_depth, 20), (_refused, 40),
    (_refused_lowering, 40), (_calls_x_globals, 40), (_keywords, 25), (_nested, 12),
    (_chain, 30), (_sum, 40), (_constants, 40), (_elif, 40), (_first_set, 40),
    (_functions, 40), (_functions_x_globals, 40), (_circle, 40),
    (_int_views, 40), (_int_calls, 6), (_int_loops, 20),
    (_text_views, 40), (_macros, 15),
    (_module_code, 40), (_modules, 25),
], ids=lambda x: x.__name__.strip("_") if callable(x) else "")
def test_twice_the_program_more_is_twice_the_work_more(
        shape: Callable[[int], str], size: int, tmp_path: Path) -> None:
    """From `size` to twice that, and from there to four times. The difference leaves out
    what does not depend on the size, which would hide a small part that grows faster."""
    (tmp_path / "macros.py").write_text(_SHOW)
    for k in range(4 * size):
        (tmp_path / f"m{k}.py").write_text(
            f"from tpy import int32\ndef f{k}(n: int32) -> int32:\n    return n\n")
    done = [_work(shape(n), tmp_path) for n in (size, 2 * size, 4 * size)]
    for first, second, third in zip(*done):
        assert 0 < third - second < _LIMITS.get(shape, 2.02) * (second - first), done
