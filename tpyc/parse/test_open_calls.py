"""Which bracketed calls start at a variable of a function or class body, by
Python's own scope resolution."""
from __future__ import annotations

import ast

import pytest

from .open_calls import brackets_on_own_names


@pytest.mark.parametrize("source, own", [
    ("def f(x): x[0].m()", True),
    ("def f(): x[0].m()", False),
    ("def f():\n    x[0](1)\n    x = 1", True),
    ("def f():\n    for x in y: x[0].m()", True),
    ("def f():\n    with y as x: x[0].m()", True),
    ("def f():\n    try: pass\n    except E as x: x[0].m()", True),
    ("def f():\n    if (x := y): x[0].m()", True),
    ("def f():\n    import x\n    x[0].m()", True),
    ("def f(x):\n    def g(): x[0].m()", True),
    ("def f(x):\n    def g():\n        nonlocal x\n        x[0].m()", True),
    ("def f(x):\n    def g():\n        global x\n        x[0].m()", False),
    ("def f():\n    global x\n    x = 1\n    x[0].m()", False),
    ("g = lambda x: x[0].m()", True),
    ("y = [x[0].m() for x in z]", True),
    ("y = {x[0](1): 1 for x in z}", True),
    ("y = [i for x in z for i in x[0].m()]", True),
    # The enclosing scope evaluates the first iterable and a default.
    ("y = [x for x in x[0].m()]", False),
    ("def f(x=x[0].m()): pass", False),
    ("for x in y: x[0].m()", False),
    ("class C:\n    x = 1\n    y = x[0].m()", True),
    ("class C:\n    x = 1\n    def f(self): x[0].m()", False),
    ("class C:\n    def f(self, __x): __x[0].m()", True),
    # A nested def takes type arguments, and a type parameter is no variable.
    ("def f():\n    def x[T](): pass\n    x[0](1)", False),
    ("def f():\n    def x(): pass\n    def g(): x[0](1)", False),
    ("def f[x](y): x[0].m()", False),
    ("class C[x]:\n    def f(self): x[0].m()", False),
    # Python's own name, which the class's table does not hold.
    ("class C:\n    def f(self): __class__[0]()", False),
])
def test_whose_name_the_brackets_follow(source: str, own: bool) -> None:
    tree = ast.parse(source)
    assert len(brackets_on_own_names(tree, source)) == own


def test_a_long_elif_chain_beside_a_bracketed_call() -> None:
    arms = "".join(f"    elif n == {i}: return {i}\n" for i in range(200))
    source = f"def f(n):\n    if n < 0: return 0\n{arms}def g(x): x[0].m()\n"
    assert len(brackets_on_own_names(ast.parse(source), source)) == 1


def test_a_module_python_refuses_is_not_reported_here() -> None:
    source = "def f(x):\n    x[0].m()\n    nonlocal y"
    assert not brackets_on_own_names(ast.parse(source), source)


def test_no_bracketed_call_skips_symtable(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*args: object) -> None:
        raise AssertionError("symtable built")
    monkeypatch.setattr("tpyc.parse.open_calls.respelled_symtable", fail)
    source = "def f(x): return x[0] + x.m() + x(1)"
    assert not brackets_on_own_names(ast.parse(source), source)
