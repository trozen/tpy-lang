"""Calls of a program's own call macros: what name is one, where an argument
goes, and what the diagnostics say."""
import shutil
from pathlib import Path

import pytest

from tpyc import get_lib_dir
from tpyc.compiler import Compiler
from tpyc.diagnostics import NotSupportedYet, SemanticError
from tpyc.parse.nodes import TpyBlock, TpyVarDecl, walk_body_stmts
from tpyc.sema import call_expander

_LIB = get_lib_dir() / "tpy"
_PING = '''\
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import ast, call_macro, resolver_macro


@call_macro
def ping(ctx, x):
    return ast.int_lit(7)


@resolver_macro
def pick(ctx, x):
    return ctx.function("run")
'''
# One of each kind that runs at a call.
_LATER = '''\
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import (MacroNotSupportedYet, builder_macro, builder_terminal,
                            call_macro, resolver_macro)


@call_macro
def later(ctx, x):
    raise MacroNotSupportedYet("later() of a text")


@resolver_macro
def choose(ctx, x):
    raise MacroNotSupportedYet("choose() of a text")


@builder_macro
class Maker:
    def __init__(self, ctx, args):
        raise MacroNotSupportedYet("a Maker of a text")


@builder_macro
class Made:
    def __init__(self, ctx, args):
        pass

    @builder_terminal
    def end(self, ctx, args):
        raise MacroNotSupportedYet("the end of a Made")
'''
# Macros that ask for their argument in place. The last ones give it to another
# macro, which runs `print(2)` first, or reads it later.
_PLACED = '''\
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import ast, call_macro, types


def block(ctx, x, text):
    return ast.block(ast.quote(text, names={
        "A": ctx.in_place(x), "i": ast.fresh_tmp("i"), "j": ast.fresh_tmp("j"),
        "hash": ctx.builtin("hash"), "max": ctx.builtin("max"), "m": ctx.module()}))


@call_macro
def once(ctx, x):
    return block(ctx, x, "hash(A)")


@call_macro
def twice(ctx, x):
    return block(ctx, x, "hash(A)\\nhash(A)")


@call_macro
def in_lambda(ctx, x):
    return block(ctx, x, "hash(max([1, 2], key=lambda i: A))")


@call_macro
def in_generator(ctx, x):
    return block(ctx, x, "for i in (A for j in [1, 2]):\\n    hash(i)")


@call_macro
def second(ctx, x):
    return ast.block(ast.quote("p(2)\\np(A)", names={
        "p": ctx.builtin("print"), "A": x.expr}))


@call_macro
def in_a_macro(ctx, x):
    return block(ctx, x, "m.second(A)")


@call_macro
def later(ctx, x):
    return ast.block(ast.quote("h(k([1, 2], key=lambda i: A))", names={
        "h": ctx.builtin("hash"), "k": ctx.builtin("max"), "i": ast.fresh_tmp("i"),
        "A": x.expr}))


@call_macro
def in_a_later_macro(ctx, x):
    return block(ctx, x, "m.later(A)")


@call_macro
def beside_an_int8(ctx, x, y):
    return ast.block(ast.quote("h(A)\\nh(B)", names={
        "h": ctx.builtin("hash"), "A": ctx.in_place(x), "B": ctx.bind(y, types.int8)}))


@call_macro
def pair(ctx, x, y):
    return ast.block(ast.quote("h(A)\\nh(B)", names={
        "h": ctx.builtin("repr"), "A": ctx.in_place(x), "B": ctx.in_place(y)}))
'''
# Macros of about 1500 nodes: at the program's call, and in a helper.
_LARGE = '''\
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import ast, call_macro, types


@call_macro
def large(ctx):
    return ast.block([ast.expr_stmt(ast.int_lit(1)) for _ in range(750)])


@call_macro
def helped(ctx, n):
    call = lambda: ast.expr_stmt(ast.method_call(ctx.module(), "large", []))
    h = ctx.emit_function("work", [], types.int32, [
        *(call() for _ in range(n.expr.value)), ast.return_(ast.int_lit(1))])
    return ast.call(h, [])
'''


def _entry(source: str, tmp_path: Path, macros: str = _PING, lib: Path = _LIB):
    (tmp_path / "mac.py").write_text(macros)
    (tmp_path / "prog.py").write_text(source)
    compiler = Compiler(tmp_path / "prog.py", default_int="int32", lib_dirs=[lib])
    return next(m for m in compiler.compile() if m.is_entry_point)


def _variables(source: str, tmp_path: Path) -> list[str]:
    """The variables of the blocks that the macros of `_PLACED` give in `f`."""
    [f] = [f for f in _entry(source, tmp_path, _PLACED).ast.functions if f.name == "f"]
    names: list[str] = []

    def note(stmt: object) -> None:
        if isinstance(stmt, TpyBlock):
            names.extend(str(s.name) for s in stmt.body if isinstance(s, TpyVarDecl))
    walk_body_stmts(f.body, lambda _e: None, note)
    return names


@pytest.mark.parametrize("macro, variables", [
    ("once", 0), ("twice", 1), ("in_lambda", 1), ("in_generator", 1), ("in_a_macro", 1)])
def test_an_argument_stays_in_place_where_it_runs_once_and_first(
        tmp_path: Path, macro: str, variables: int) -> None:
    names = _variables("import mac\ndef g() -> int:\n    return 1\ndef f() -> None:\n"
                       f"    mac.{macro}(g())\n", tmp_path)
    assert len([n for n in names if n.endswith("_x")]) == variables


@pytest.mark.parametrize("call, variables", [
    # A macro may read what it is given in code that runs later.
    ("in_a_later_macro(n)", 1),
    ("once(n)", 0),
    # The conversion of `y` can raise, and `g()` runs before it.
    ("beside_an_int8(g(), n)", 2),
    ("beside_an_int8(g(), 3)", 1),
    ("beside_an_int8(n, n)", 1),
    ("pair(n, g())", 1),
    ("pair(g(), n)", 0),
])
def test_what_else_the_call_does_decides_for_an_argument_in_place(
        tmp_path: Path, call: str, variables: int) -> None:
    names = _variables("import mac\ndef g() -> int:\n    return 1\ndef f(n: int) -> None:\n"
                       f"    mac.{call}\n    n = 2\n", tmp_path)
    assert len(names) == variables


@pytest.mark.parametrize("later", [
    "def inc() -> int:\n        nonlocal n\n        n += 1\n        return n\n    mac.pair(n, inc())",
    "g = ((n := i) for i in [5])\n    mac.pair(n, sum(g))",
])
def test_a_local_that_code_run_later_assigns_gets_a_variable(tmp_path: Path, later: str) -> None:
    assert len(_variables(
        f"import mac\ndef f(m: int) -> None:\n    n = 1\n    {later}\n", tmp_path)) == 2


@pytest.mark.parametrize("body, refused", [
    ("large(); large(); large()", False),
    ("helped(1); helped(1)", False),
    ("helped(2)", True),
])
def test_the_node_limit_is_one_calls_its_helpers_included(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, body: str, refused: bool) -> None:
    monkeypatch.setattr(call_expander, "_NODE_CAP", 2000)
    source = "from mac import helped, large\ndef f() -> None:\n    " + body + "\n"
    if not refused:
        _entry(source, tmp_path, _LARGE)
        return
    with pytest.raises(SemanticError, match="'large': expansions exceed 2000 nodes") as error:
        _entry(source, tmp_path, _LARGE)
    assert error.value.loc.line == 3


def test_the_variables_of_a_call_end_with_it(tmp_path: Path) -> None:
    """Else each later `if` joins those of every call above it."""
    entry = _entry("import mac\ndef g() -> int:\n    return 1\nn = 1\nif n > 0:\n"
                   "    mac.pair(g(), g())\n", tmp_path, _PLACED)
    ctx = entry.analyzer.ctx
    [block] = [s for t in entry.ast.top_level_stmts for b in t.sub_bodies() for s in b]
    assert len(block.names) == 2
    assert [n for n in block.names if ctx.global_ns.lookup(n) is not None] == []


@pytest.mark.parametrize("written, said", [
    ("x = work()\nmac.pair(1, x)\nprint(x)\n",
     "binding an argument moves the coroutine out of 'x' "),
    ("x = work()\ny = x\nprint(x)\n", "binding 'y' moves the coroutine out of 'x' "),
    ("def f(b: bool) -> None:\n    mac.pair(1, work() if b else work())\n",
     "cannot bind an argument as a borrowed coroutine reference"),
    ("from typing import Iterator\ndef items(xs: list[int]) -> Iterator[int]:\n"
     "    for x in xs:\n        yield x\ndef f(c: bool) -> Iterator[int]:\n"
     "    mac.pair(1, items([1, 2]) if c else items([5]))\n    yield 1\n",
     "cannot bind an argument from this expression inside a generator"),
    ("class B:\n    def __init__(self, n: int) -> None:\n        self.n = n\n"
     "class H:\n    def __init__(self, bp: tuple[B, B]) -> None:\n        self.bp = bp\n"
     "def f(v: B, h: H, c: bool) -> None:\n    p = (B(1), v)\n    p = (B(2), v)\n"
     "    s = h.bp\n    mac.pair(1, p if c else s)\n    p[0].n += 1\n",
     "an argument is bound to 'p', which keeps objects"),
    ("mac.beside_an_int8(1, 'a')\n", "Type mismatch in argument 'y': expected int8, got"),
])
def test_a_refusal_names_no_variable_of_the_macro(
        tmp_path: Path, written: str, said: str) -> None:
    try:
        entry = _entry(f"import mac\nasync def work() -> int:\n    return 3\n\n\n{written}",
                       tmp_path, _PLACED)
        found = [d.message for d in entry.analyzer.ctx.diagnostics if d.level.value == "error"]
    except SemanticError as refused:
        found = [refused.message]
    assert [m[:len(said)] for m in found] == [said]


@pytest.mark.parametrize("name, body, what", [
    ("later", "later('x')", "later() of a text"),
    ("choose", "choose('x')", "choose() of a text"),
    ("Maker", "m = Maker('x')", "a Maker of a text"),
    ("Made", "m = Made()\nm.end()", "the end of a Made"),
])
def test_a_macro_refuses_what_it_has_no_code_for_yet(
        tmp_path: Path, name: str, body: str, what: str) -> None:
    with pytest.raises(NotSupportedYet) as refused:
        _entry(f"from mac import {name}\n{body}\n", tmp_path, _LATER)
    assert (refused.value.message, refused.value.loc.line) == (
        f"compiling {what} is not supported yet", 1 + len(body.split("\n")))


@pytest.fixture
def rounding(tmp_path: Path) -> Path:
    """The library, with a `round` that is a call macro."""
    lib = tmp_path / "lib"
    shutil.copytree(_LIB, lib, ignore=shutil.ignore_patterns("__pycache__"))
    (lib / "tpy" / "round_macro.py").write_text('''\
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import ast, call_macro


@call_macro
def round(ctx, x):
    return ast.block([ast.expr_stmt(ast.call(ctx.builtin("abs"), [x.expr]))])
''')
    init = lib / "tpy" / "_builtins" / "__init__.py"
    text = init.read_text()
    assert text.count(" round,") == 1
    init.write_text(text.replace(" round,", "") + "from ..round_macro import round\n")
    return lib


@pytest.mark.parametrize("program, message", [
    ("round[int](1)", "'round' is called with a subscript; it takes no type arguments or index"),
    ("def f() -> int:\n    return round(1)", "'round' gives no value to return"),
    ("round('a')", "No matching overload for 'round' with argument types (str)"),
])
def test_a_builtin_that_is_a_macro_is_a_function_to_its_callers(
        rounding: Path, tmp_path: Path, program: str, message: str) -> None:
    with pytest.raises(SemanticError) as refused:
        _entry(f"from builtins import round\n{program}\n", tmp_path, lib=rounding)
    assert refused.value.message == message
    assert "macro" not in refused.value.format()
