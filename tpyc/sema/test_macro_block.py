"""Call macros that give statements (`ast.block`) and bind their arguments
(`ctx.bind`), through the front end: the C++ side refuses a block, so no
snippet case can show an accepted one."""

import re
import textwrap
from pathlib import Path
from typing import Iterator

import pytest

from .. import get_lib_dir
from ..codegen_error import CodeGenError
from ..compilation_context import activate_compiler
from ..compiler import Compiler
from ..diagnostics import SemanticError, format_diagnostics
from ..identity_map import IdentitySet
from ..liveness import _collect_reads_expr, analyze_last_uses
from ..parse.nodes import (SourceLocation, TpyBlock, TpyExpr, TpyFunction,
                           TpyNestedDef, TpyReturn, TpyStmt, TpyVarDecl)
from .init_effects import InitEffects, init_has_effects

_MAC = """\
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import INT32, ast, call_macro


@call_macro
def show(ctx, x):
    return ast.block(ast.quote("p(A)", names={
        "p": ctx.builtin("print"), "A": ctx.bind(x)}))


@call_macro
def never(ctx, x):
    # Reads its argument in dead code only.
    return ast.block(ast.quote("if False:\\n    A", names={"A": ctx.bind(x)}))


@call_macro
def two_types(ctx, x):
    return ast.block([ast.expr_stmt(ctx.bind(x, INT32)), ast.expr_stmt(ctx.bind(x))])


@call_macro
def again(ctx, x):
    # A macro whose block calls another block macro.
    return ast.block([ast.expr_stmt(
        ast.call(ctx.caller_ref("show"), [ctx.bind(x)]))])


@call_macro
def hold(ctx, *args, **named):
    # Binds every argument, the last one first, and uses none.
    for a in reversed([*args, *named.values()]):
        ctx.bind(a)
    return ast.block([])


@call_macro
def swapped(ctx, first, second):
    b, a, a2 = ctx.bind(second), ctx.bind(first), ctx.bind(first)
    return ast.block(ast.quote("p(B, A, A2)", names={
        "p": ctx.builtin("print"), "A": a, "A2": a2, "B": b}))


@call_macro
def clamp(ctx, x):
    v = ast.fresh_tmp("v")
    return ast.block(ast.quote("v = A\\nif v > 10:\\n    v = 10", names={
        "v": v, "A": ctx.bind(x)}), ast.name(v))


@call_macro
def loops(ctx, n):
    # `break` and `continue` of the block's own loop.
    i = ast.fresh_tmp("i")
    return ast.block(ast.quote(
        "for i in r(N):\\n    if i == 1:\\n        continue\\n    if i > 2:\\n"
        "        break\\n    p(i)", names={
            "i": i, "r": ctx.builtin("range"), "p": ctx.builtin("print"),
            "N": ctx.bind(n)}))


@call_macro
def total(ctx, it):
    return ast.block(ast.quote("p(s(A))", names={
        "p": ctx.builtin("print"), "s": ctx.builtin("sum"),
        "A": ctx.bind(it)}))


@call_macro
def total_inside(ctx, it):
    return ast.block([ast.expr_stmt(
        ast.call(ctx.caller_ref("total"), [ctx.bind(it)]))])


@call_macro
def lent(ctx, x):
    # A generated name for the argument as written.
    return ast.block(ast.quote("g = A\\np(g.n)", names={
        "g": ast.fresh_tmp("g"), "p": ctx.builtin("print"), "A": x.expr}))


@call_macro
def give(ctx, f, x):
    return ast.block([ast.expr_stmt(ast.call(f.expr, [ctx.bind(x)]))])


@call_macro
def defer(ctx, fs, x):
    return ast.block(ast.quote("F.append(lambda: A)", names={
        "F": ctx.bind(fs), "A": ctx.bind(x)}))


@call_macro
def defer_loop(ctx, fs):
    return ast.block(ast.quote("for i in r(3):\\n    F.append(lambda: i)", names={
        "r": ctx.builtin("range"), "i": ast.fresh_tmp("i"),
        "F": ctx.bind(fs)}))


@call_macro
def run(ctx, x):
    return ast.block([ast.expr_stmt(x.expr)])


@call_macro
def deferred(ctx, fs, x):
    return ast.block(ast.quote("F.append(lambda: X)", names={
        "F": fs.expr, "X": x.expr}))


@call_macro
def deferred_too(ctx, fs, x):
    return deferred(ctx, fs, x)


@call_macro
def both(ctx, fs, x):
    return ast.block([ast.expr_stmt(ast.method_call(
        ctx.module(), name, [fs.expr, x.expr]))
        for name in ("deferred", "deferred_too")])


@call_macro
def raising(ctx):
    def stmts():
        raise KeyError("k")
        yield
    block = ast.block([])
    block.stmts = stmts()
    return block


@call_macro
def valued(ctx, x):
    return ast.block([], 5)


@call_macro
def no_value(ctx):
    pass


@call_macro
def a_list(ctx):
    return []


@call_macro
def an_int(ctx):
    return 5


@call_macro
def a_macro_value(ctx):
    return ctx


@call_macro
def quoted(ctx, x, y=None, *, src: str):
    # `src` with A for the first argument bound, N for the plain name of that,
    # X and Y for the arguments as written, and generated names g, h.
    names = {"X": x.expr, "g": ast.fresh_tmp("g"), "h": ast.fresh_tmp("h")}
    if "A" in src or "N" in src:
        names["A"] = ctx.bind(x)
        names["N"] = names["A"].name
    if y is not None:
        names["Y"] = y.expr
    for name in ("len", "print", "range", "ValueError", "StopIteration"):
        names[name] = ctx.builtin(name)
    return ast.block(ast.quote(src, names=names))


@call_macro
def retyped(ctx, x):
    return ast.block(ast.quote("v = A\\nv = 'a'", names={
        "v": ast.fresh_tmp("v"), "A": ctx.bind(x)}))


@call_macro
def through(ctx, x):
    # An expression macro that calls a block macro.
    return ast.method_call(ctx.module(), "retyped", [x.expr])


@call_macro
def around(ctx, x):
    return ast.block([ast.expr_stmt(
        ast.method_call(ctx.module(), "through", [x.expr]))])


@call_macro
def waits(ctx, x):
    return ast.quote_expr("await X", names={"X": x.expr})


@call_macro
def waits_inside(ctx, x):
    return ast.block([ast.expr_stmt(
        ast.method_call(ctx.module(), "waits", [x.expr]))])


@call_macro
def recalled(ctx, x):
    # The call handed in, made one of a block macro.
    x.expr.func = ctx.caller_ref("show")
    return x.expr


@call_macro
def from_iterator(ctx, x):
    return ast.block(iter(ast.quote("p(A)", names={
        "p": ctx.builtin("print"), "A": ctx.bind(x)})))


@call_macro
def emptied(ctx):
    block = ast.block([])
    block.stmts = None
    return block


@call_macro
def decided(ctx):
    # A test sema decides ends the block: what follows is not analyzed.
    return ast.block(ast.quote("if True:\\n    raise E('x')", names={
        "E": ctx.builtin("ValueError")}))


@call_macro
def fail(ctx):
    return ast.block(ast.quote("raise E('x')", names={
        "E": ctx.builtin("ValueError")}))


@call_macro
def forever(ctx, x):
    return ast.block([ast.expr_stmt(
        ast.method_call(ctx.module(), "forever", [x.expr]))])


@call_macro
def edits(ctx, x):
    bound = ctx.bind(x)
    x.expr.args = []
    return ast.block([ast.expr_stmt(
        ast.call(ctx.builtin("print"), [bound]))])


@call_macro
def helped(ctx, x):
    v = ast.fresh_tmp("v")
    twice = ctx.emit_function("twice", [(v, INT32)], INT32, ast.quote(
        "return v * 2", names={"v": v}))
    return ast.block([ast.expr_stmt(ast.call(
        ctx.builtin("print"), [ast.call(twice, [ctx.bind(x)])]))])


@call_macro
def given(ctx, x):
    return ast.block([], ctx.bind(x))


@call_macro
def lengths(ctx, x):
    g = ast.fresh_tmp("g")
    size = ctx.builtin("len")
    return ast.block(
        ast.quote("g = [L(X)]", names={"g": g, "L": size, "X": x.expr}),
        ast.lambda_([], ast.call(size, [ast.name(g)])))
"""

_IMPORT = ("from mac import "
           + ", ".join(re.findall(r"@call_macro\ndef (\w+)", _MAC)) + "\n")


def _front(tmp_path: Path, main: str, dep: str = ""
           ) -> tuple[Compiler, list[str]]:
    """The program after analysis, and its diagnostics; `dep` is a module it
    imports `helper` and `LEVEL` from."""
    (tmp_path / "mac.py").write_text(_MAC)
    if dep:
        (tmp_path / "dep.py").write_text(dep)
        main = "from dep import LEVEL, helper\n" + textwrap.dedent(main)
    (tmp_path / "main.py").write_text(_IMPORT + textwrap.dedent(main))
    compiler = Compiler(tmp_path / "main.py", lib_dirs=[get_lib_dir() / "tpy"])
    compiler.compile()
    entry = [m for m in compiler.modules.values() if m.is_entry_point]
    return compiler, [text for _, text in format_diagnostics(compiler, entry)]


def _refusal(tmp_path: Path, main: str) -> str:
    with pytest.raises(SemanticError) as caught:
        _front(tmp_path, main)
    return caught.value.format()


def _function(compiler: Compiler, name: str) -> TpyFunction:
    entry = next(m for m in compiler.modules.values() if m.is_entry_point)
    return next(f for f in entry.ast.functions if f.name == name)


def _statements(stmts: list[TpyStmt]) -> Iterator[TpyStmt]:
    for s in stmts:
        yield s
        for body in s.sub_bodies():
            yield from _statements(body)


def _blocks(compiler: Compiler, name: str) -> list[TpyBlock]:
    return [s for s in _statements(_function(compiler, name).body)
            if isinstance(s, TpyBlock)]


def _bound(block: TpyBlock) -> list[tuple[str, TpyExpr | None]]:
    """The variables the block's own statements start with."""
    return [(str(s.name), s.init) for s in block.body
            if isinstance(s, TpyVarDecl)]


def test_a_block_passes_the_front_end_wherever_its_call_may_stand(tmp_path):
    compiler, said = _front(tmp_path, '''
        import asyncio
        from typing import Iterator


        def function(n: int) -> int:
            show(n + 1)
            again(n)
            loops(n)
            if n > 3:
                show("big")
            for i in range(n):
                show(i)
                if i > 1:
                    break
            while n > 100:
                hold(n)
                n -= 1
            try:
                fail()
            except ValueError as e:
                show(1)
            else:
                show(2)
            finally:
                show(3)
            match n:
                case 1:
                    show(n)
                case _:
                    pass
            return clamp(n)


        def nothing(n: int) -> None:
            return show(n)


        class M:
            def __enter__(self) -> int:
                return 1

            def __exit__(self, et, ev, tb) -> None:
                show(2)


        def nesting(n: int) -> int:
            with M() as m:
                show(m)

            def inner(k: int) -> int:
                show(k + n)
                return clamp(k)
            return inner(n)


        class C:
            v: int

            def __init__(self, v: int) -> None:
                show(v)
                self.v = v
                hold(self)

            def get(self) -> int:
                again(self.v)
                return clamp(self.v)


        def generator(n: int) -> Iterator[int]:
            for i in range(n):
                show(i)
                yield i
            show(n)


        async def step() -> int:
            return 1


        async def task() -> None:
            show(await step())


        function(2)
        nothing(1)
        show(C(1).get())
        for x in generator(2):
            again(x)
        asyncio.run(task())
        ''')
    assert said == []
    # The result is the operand of the caller's own `return`, last in the block.
    placed = _blocks(compiler, "function")[-1]
    assert isinstance(placed.body[-1], TpyReturn)
    assert placed.body[-1].value.name in placed.names


def test_bound_arguments_run_once_in_the_order_written(tmp_path):
    compiler, said = _front(tmp_path, '''
        def f(a: int, b: int) -> None:
            swapped(a + 1, b + 2)
            swapped(second=a + 1, first=b + 2)
            hold(a + 1, b + 2, last=a + 3)
        ''')
    assert said == []
    names = [[n for n, _ in _bound(b)] for b in _blocks(compiler, "f")]
    # A variable is named after the macro's parameter, unique in the module.
    bases = [[n.removeprefix("__tpy_m_").rstrip("0123456789_") for n in block]
             for block in names]
    assert bases == [["first", "second"], ["second", "first"],
                     ["args", "args", "last"]]
    flat = sum(names, [])
    assert len(set(flat)) == len(flat)


def test_only_what_never_changes_is_written_in_place(tmp_path):
    compiler, said = _front(tmp_path, '''
        from enum import Enum
        import math

        G = 5


        class Color(Enum):
            RED = 1


        class P:
            pass


        def in_place() -> None:
            def local(a: int) -> int:
                return a
            print(local(1))
            hold(1, -1, 1 << 40, 2 * 3 + 1, 1.5, "s", b"b", True, None)
            hold(lambda: 1)
            hold(in_place, local, P, Color, math)


        def generic[T](a: T) -> None:
            hold(T)


        def variables(p: int, o: int | None) -> None:
            v = p
            hold(p, v, G, o, 1 // 1, (1, "a"), [1], P(), -p)


        def outer(local: int) -> None:
            def shadowed(in_place: int, outer: int) -> int:
                hold(in_place, outer)
                return in_place

            def shadows(shadowed: int) -> int:
                # The parameter, not the def of the function around.
                hold(shadowed, local)
                return shadowed
            print(shadowed(1, 2) + shadows(3))


        def imported() -> None:
            hold(helper, LEVEL)
        ''', dep="LEVEL = 3\n\n\ndef helper() -> int:\n    return 1\n")
    assert said == []
    assert [_bound(b) for b in _blocks(compiler, "in_place")] == [[], [], []]
    assert [len(_bound(b)) for name in (
        "generic", "variables", "imported") for b in _blocks(compiler, name)
    ] == [0, 9, 1]
    defs = [s.func for s in _function(compiler, "outer").body
            if isinstance(s, TpyNestedDef)]
    assert [len(_bound(s)) for f in defs for s in f.body
            if isinstance(s, TpyBlock)] == [2, 2]


def test_a_name_reached_through_a_module_is_as_the_imported_name(tmp_path):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text(
        "from dep import P as Q, LEVEL as DEPTH\n")
    (tmp_path / "pkg" / "sub.py").write_text("class S:\n    pass\n")
    compiler, said = _front(tmp_path, '''
        import dep
        import dep as d
        import pkg
        import pkg.sub


        def in_place() -> None:
            hold(dep.P, dep.helper, dep.ident, dep.Color, d.P)
            hold(pkg.Q, pkg.sub, pkg.sub.S)


        def variables() -> None:
            hold(dep.LEVEL, d.LEVEL, dep.Color.RED, dep.ONE.n, pkg.DEPTH)


        def shadowed(dep: d.P) -> None:
            hold(dep.n)
        ''', dep=textwrap.dedent('''
        from enum import Enum

        LEVEL = 3


        class Color(Enum):
            RED = 1


        class P:
            n: int

            def __init__(self, n: int) -> None:
                self.n = n


        ONE = P(1)


        def helper() -> int:
            return 1


        def ident[T](x: T) -> T:
            return x
        '''))
    assert said == []
    assert [len(_bound(b)) for name in ("in_place", "variables", "shadowed")
            for b in _blocks(compiler, name)] == [0, 0, 5, 1]


@pytest.mark.parametrize("arg, said", [
    ("dep.P.make", "'dep.P' is not a variable"),
    ("dep.missing", "'dep' is not a variable"),
])
def test_a_member_of_a_module_that_names_no_definition(tmp_path, arg, said):
    (tmp_path / "dep.py").write_text(
        "class P:\n    @staticmethod\n    def make() -> int:\n"
        "        return 1\n")
    assert said in _refusal(
        tmp_path, f"import dep\n\n\ndef f() -> None:\n    hold({arg})\n")


@pytest.mark.parametrize("body, said", [
    ("hold(~1.5)", "Invalid operand type for unary '~'"),
    ("hold(~(not 1))", "Invalid operand type for unary '~'"),
    ("hold(1.5 << 1)", "Invalid operand types for '<<'"),
    # A name something else binds too is no constant.
    ("if n:\n        hold(g)\n        g = 12\n    else:\n"
     "        def g() -> int:\n            return 1\n        print(g())",
     "variable 'g' may not be assigned"),
])
def test_an_argument_nothing_reads_is_still_evaluated(tmp_path, body, said):
    assert said in _refusal(tmp_path, f"def f(n: int) -> None:\n    {body}\n")


@pytest.mark.parametrize("src", [
    "{} = 1", "{} += 1", "{}, g = 1, 2", "del {}",
    "for {} in range(2):\n    print(1)",
    "try:\n    print(1)\nexcept ValueError as {}:\n    print(2)",
    "with print(1) as {}:\n    print(2)",
    "match 1:\n    case {}:\n        print(2)",
    "print([{0} for {0} in range(2)])", "g = lambda {}: 1",
])
def test_an_argument_is_never_assigned_to(tmp_path, src):
    # An element of the caller's is no less one.
    if src in ("{} = 1", "del {}"):
        assert "assigns to an argument" in _refusal(
            tmp_path, "def f(xs: list[int]) -> None:\n"
            f"    quoted(xs[0], src={src.format('X')!r})\n")
    # Bound, its plain name, and as written.
    for name in "ANX":
        text = src.format(name)
        assert ("call macro 'quoted' assigns to an argument; copy it to a "
                "generated name first (ast.fresh_tmp)") in _refusal(
            tmp_path, f"def f(n: int) -> None:\n    quoted(n, src={text!r})\n")


@pytest.mark.parametrize("src, what", [
    ("global g\ng = 1", "expands to a 'global'"),
    ("nonlocal g\ng = 1", "expands to a 'nonlocal'"),
    ("continue", "expands to a 'continue'"),
    ("yield 1", "expands to a 'yield' outside its arguments"),
    ("print((g := 1))", "cannot build ':='"),
    ("async for g in X:\n    print(g)", "expands to an 'async for' outside"),
    ("async with X as g:\n    print(g)", "expands to an 'async with' outside"),
    ("g += 1", "reads the fresh binder 'g' where the expansion never binds it"),
    ("raise A", "builds the generated name 'x' directly"),
    ("while A > 1:\n    print(1)\nelse:\n    break", "expands to a 'break'"),
])
def test_what_a_block_may_not_hold(tmp_path, src, what):
    assert f"call macro 'quoted' {what}" in _refusal(
        tmp_path, f"def f(n: int) -> None:\n    quoted(n, src={src!r})\n")


@pytest.mark.parametrize("src, said", [
    ("g: Missing = A", "Unknown type: Missing"),
    ("try:\n    print(A)\nexcept len:\n    print(1)",
     "'len' is a builtin function here, not a type"),
    ("match A:\n    case 'a':\n        print(1)",
     "str literal pattern not valid for subject type 'int'"),
])
def test_what_a_block_spells_in_a_clause_is_the_macros(tmp_path, src, said):
    refused = _refusal(
        tmp_path, f"def f(n: int) -> None:\n    quoted(n, src={src!r})\n")
    assert f":3: error: {said}" in refused
    assert refused.endswith("(in the expansion of call macro 'quoted')")


def test_a_block_macro_that_calls_itself_is_refused(tmp_path):
    refused = _refusal(tmp_path, "def f(n: int) -> None:\n    forever(n)\n")
    assert "macro 'forever': expansion nested deeper than 16" in refused


def test_a_bound_argument_is_what_the_caller_wrote(tmp_path):
    compiler, _ = _front(tmp_path,
                         "def f(n: int) -> None:\n    edits(abs(n))\n")
    [block] = _blocks(compiler, "f")
    [(_, value)] = _bound(block)
    assert len(value.args) == 1


def test_a_block_may_call_a_helper_its_macro_emits(tmp_path):
    compiler, said = _front(tmp_path,
                            "def f(n: int) -> None:\n    helped(n)\n")
    assert said == []
    [block] = _blocks(compiler, "f")
    assert len(_bound(block)) == 1


def test_an_assignment_expression_in_a_bound_argument_is_the_callers(tmp_path):
    # `w` is read after the block, so what it borrows is borrowed after it.
    _, said = _front(tmp_path, '''
        class P:
            n: int

            def __init__(self, n: int) -> None:
                self.n = n


        def f(xs: list[P]) -> None:
            quoted((w := xs[0]), src="print(A.n)")
            xs.append(P(2))
            print(w.n)
        ''')
    [line] = said
    assert "Mutation of 'xs' while borrowed" in line


def test_an_await_of_a_macro_the_block_calls_is_the_blocks(tmp_path):
    main = '''
        async def step() -> int:
            return 1


        async def f() -> None:
            {}(step())
            show(waits(step()))


        async def chosen(q: int) -> None:
            show(2 if q else await step())
            show(q and await step())
        '''
    assert _front(tmp_path, main.format("show"))[1] == []
    refused = _refusal(tmp_path, main.format("waits_inside"))
    assert ("call macro 'waits' expands to an 'await' outside its arguments "
            "(in the expansion of call macro 'waits_inside')") in refused


def test_a_written_name_of_the_generated_form_is_avoided(tmp_path):
    # The second function spells the name with a full-width letter, which
    # Python reads as the plain one.
    compiler, said = _front(tmp_path, '''
        def __tpy_m_x() -> int:
            return 5


        def f(__\uff54py_m_v: int) -> int:
            show(__tpy_m_x())
            return clamp(__\uff54py_m_v)
        ''')
    assert said == []
    made = [n for b in _blocks(compiler, "f") for n in b.names]
    assert len(made) == 3
    assert not {"__tpy_m_x", "__tpy_m_v"} & set(made)


_OWNED = '''
    from tpy import Own, nocopy


    @nocopy
    class R:
        n: int

        def __init__(self, n: int) -> None:
            self.n = n


    def eat(r: Own[R]) -> int:
        return r.n
    '''


def _last_uses(fn: TpyFunction, name: str) -> list[bool]:
    """For each read of `name` in source order, whether it is the last use."""
    last = analyze_last_uses(fn.body, repeated_reads=IdentitySet())
    return [r in last for s in _statements(fn.body) for e in s.exprs()
            for r in _collect_reads_expr(e) if r.name == name]


def test_a_block_borrows_what_it_names_and_moves_what_it_gives(tmp_path):
    compiler, said = _front(tmp_path, textwrap.dedent(_OWNED) + textwrap.dedent('''
        def named(r: Own[R]) -> None:
            lent(r)


        def bound(r: Own[R]) -> None:
            show(r.n)


        def consumed(r: Own[R]) -> None:
            show(eat(r))


        def element(rs: Own[list[R]]) -> None:
            lent(rs[0])


        def unpacked(r: Own[tuple[R, R]]) -> None:
            quoted(r, src="g, h = X\\nprint(g.n + h.n)")


        def displayed(r: Own[R]) -> None:
            quoted((r, [1]), src="g = X\\nprint(g[1])")


        def selected(r: Own[R], s: R, c: bool) -> None:
            lent(r if c else s)


        def beside(r: Own[R]) -> None:
            # The unpacking's own temporaries are the block's too.
            quoted(r, src="g, h = X, len('a')\\nprint(g.n + h)")


        def owned(r: Own[R]) -> None:
            # A list takes its elements, as in an argument of a function.
            quoted([r], src="g = X\\nprint(len(g))")


        def written(r: Own[R]) -> None:
            g = r
            print(g.n)
        '''))
    assert said == []
    uses = {name: _last_uses(_function(compiler, name), "rs" if
                             name == "element" else "r")
            for name in ("named", "bound", "consumed", "element", "unpacked",
                         "displayed", "selected", "beside", "owned",
                         "written")}
    # The generated name ends with the block, before the caller's object does.
    assert uses == {"named": [False], "bound": [False], "consumed": [True],
                    "element": [False], "unpacked": [False],
                    "displayed": [False], "selected": [False],
                    "beside": [False], "owned": [True], "written": [True]}


def test_a_nocopy_local_is_not_given_away_through_a_bound_argument(tmp_path):
    main = textwrap.dedent(_OWNED)
    _, said = _front(tmp_path, main + textwrap.dedent('''
        def f() -> None:
            give(eat, R(1))
        '''))
    assert said == []
    refused = _refusal(tmp_path, main + textwrap.dedent('''
        def f() -> None:
            r = R(1)
            give(eat, r)
        '''))
    assert "copy" in refused


def test_the_names_of_a_block_hold_nothing_after_it(tmp_path):
    _, said = _front(tmp_path, '''
        class P:
            n: int

            def __init__(self, n: int) -> None:
                self.n = n


        def f(xs: list[P]) -> None:
            for i in range(3):
                lent(xs[0])
                xs.append(P(i))
        ''')
    assert said == []


def test_the_loop_warning_follows_the_scope_of_the_name(tmp_path):
    _, said = _front(tmp_path, '''
        from typing import Callable


        def f() -> None:
            fs: list[Callable[[], int]] = []
            for k in range(2):
                defer(fs, k)
            for k in range(2):
                fs.append(lambda: k)
            defer_loop(fs)
        ''')
    # A bound argument is new for each call, as a parameter is. The loop
    # variable, the caller's or the block's own, is one variable in CPython.
    assert [line.split(" warning: ")[1].split(" is bound")[0]
            for line in said] == ["'k'", "'i'"]
    assert said[0].startswith("main.py:11:")
    assert said[1].endswith("(in the expansion of call macro 'defer_loop')")


@pytest.mark.parametrize("src, words", [
    ("g = A\nif g > 1:\n    g = 0\nY.append(lambda: g)", None),
    ("g = A\nY.append(lambda: g)\ng = 0", "is reassigned after the closure"),
    ("for h in range(2):\n    g = h\n    Y.append(lambda: g)",
     "is bound again on each iteration"),
])
def test_a_closure_over_a_name_the_block_binds_again(tmp_path, src, words):
    # The variable is new for each run of the block, as a called function's is.
    _, said = _front(tmp_path, f'''
        from typing import Callable


        def f(fs: list[Callable[[], int]]) -> None:
            for k in range(2):
                quoted(k, fs, src={src!r})
        ''')
    rebound = [line for line in said if "copies 'g'" not in line]
    assert len(rebound) == (words is not None)
    assert all(words in line and "'g'" in line for line in rebound)


def test_a_closure_a_block_holds_over_a_name_bound_again_after_it(tmp_path):
    _, said = _front(tmp_path, '''
        from typing import Callable


        def f(fs: list[Callable[[], int]], n: int) -> None:
            run(fs.append(lambda: n))
            n = 2
        ''')
    assert len(said) == 2 and "'n' is reassigned after the closure" in said[1]


def test_a_nested_function_a_blocks_lambda_captures(tmp_path):
    # Nothing reads `g` after the block, as after the written statement.
    _, said = _front(tmp_path, '''
        from typing import Callable


        def f(fs: list[Callable[[], int]]) -> None:
            xs = [1, 2]

            def g() -> int:
                return len(xs)
            run(fs.append(lambda: g() + 1))
        ''')
    [line] = said
    assert line.endswith("its own copy of 'xs'")


def test_what_is_known_of_a_body_is_what_its_statements_say(tmp_path):
    compiler, _ = _front(tmp_path, '''
        from tpy import ValueType


        class Quiet(ValueType):
            n: int

            def __init__(self) -> None:
                quoted(self, 1, src="X.n = Y")


        class Base:
            n: int

            def __del__(self) -> None:
                pass


        class Child(Base):
            def __del__(self) -> None:
                run(super().__del__())


        def f(q: Quiet) -> None:
            pass
        ''')
    entry = next(m for m in compiler.modules.values() if m.is_entry_point)
    [(_, quiet)] = _function(compiler, "f").params
    with activate_compiler(compiler):
        assert init_has_effects(quiet)[0] is InitEffects.NO
    [delete] = entry.analyzer.ctx.registry.get_record(
        "Child").methods["__del__"]
    assert delete.may_interrupt is False


def test_two_macros_lambdas_at_one_call_warn_each(tmp_path):
    _, said = _front(tmp_path, '''
        from typing import Callable


        def f(fs: list[Callable[[], int]], n: int) -> None:
            both(fs, n)
            n = 2
        ''')
    assert [sum(f"macro '{name}', used by 'both'" in line for line in said)
            for name in ("deferred", "deferred_too")] == [2, 2]


def test_a_block_releases_what_its_temporaries_borrow(tmp_path):
    _, said = _front(tmp_path, '''
        class P:
            n: int

            def __init__(self, n: int) -> None:
                self.n = n


        def f(xs: list[P], ys: list[tuple[P, P]]) -> None:
            quoted(xs[0], src="g, h = X, 1\\nprint(g.n)")
            xs.append(P(1))
            quoted(ys, src="for g, h in X:\\n    print(g.n)")
            ys.clear()


        def kept(xs: list[int], k: int | None) -> None:
            for i in range(3):
                if k is not None:
                    quoted((x * k for x in xs), sum,
                           src="g, h = X, 1\\nprint(Y(g))")
                k = None
        ''')
    assert said == []


def test_a_block_releases_what_a_chained_assignment_borrows(tmp_path):
    # The first target is no name, so the value has a temporary of its own.
    compiler, said = _front(tmp_path, '''
        from tpy import Own


        class P:
            n: int

            def __init__(self, n: int) -> None:
                self.n = n


        def f(xs: list[P], ys: list[P]) -> None:
            quoted(xs[0], ys, src="Y[0] = g = X\\nprint(g.n)")
            xs.append(P(1))


        def owned(r: Own[P], ys: list[P]) -> None:
            quoted(r, ys, src="Y[0] = g = X\\nprint(g.n)")
        ''')
    assert not any("while borrowed" in line for line in said)
    assert _last_uses(_function(compiler, "owned"), "r") == [False]


def test_a_view_a_block_names_ends_with_it(tmp_path):
    _, said = _front(tmp_path, '''
        from tpy import StrView


        def f(label: str) -> None:
            s = label + "a"
            quoted(s, src="g: StrView = X\\nprint(g)")
            s = label + "b"
            print(s)
        ''')
    assert said == []


def test_a_view_of_an_argument_is_returned_as_from_a_function(tmp_path):
    main = "from tpy import StrView\n\n\n" \
        "def f(s: str) -> StrView:\n    return given({})\n"
    assert _front(tmp_path, main.format("s"))[1] == []
    assert "Cannot return StrView referencing a local or temporary" in (
        _refusal(tmp_path, main.format("s + 'x'")))


def test_the_clones_of_a_method_warn_once_about_a_generated_name(tmp_path):
    _, said = _front(tmp_path, '''
        from typing import Callable
        from tpy import auto_readonly


        class Bag:
            items: list[int]

            def __init__(self) -> None:
                self.items = [1]

            @auto_readonly
            def reader(self) -> Callable[[], int]:
                return lengths(self.items)
        ''')
    [line] = said
    assert "copies the object 'g' refers to" in line


def test_a_name_a_block_binds_again_is_a_new_object(tmp_path):
    # `h` refers to the first object, so giving the second one away is a move.
    _, said = _front(tmp_path, textwrap.dedent(_OWNED) + textwrap.dedent('''
        def f() -> None:
            quoted(eat, R, src="g = Y(1)\\nh = g\\n"
                               "g = Y(2)\\nX(g)\\nprint(h.n)")
        '''))
    assert said == []


def test_a_bound_object_stored_is_a_copy(tmp_path):
    _, said = _front(tmp_path, '''
        class P:
            n: int

            def __init__(self, n: int) -> None:
                self.n = n


        def f(xs: list[P], ys: list[P], p: P) -> None:
            give(xs.append, p)
            give(xs.append, ys[0])
            p.n = 2
        ''')
    # No name of the program leads to the element: the variable that holds it
    # is not named.
    assert [line.split("copies", 1)[1] for line in said] == [
        " P into owned storage; use copy() to make this explicit "
        "(in the expansion of call macro 'give')"] * 2


def test_a_bound_argument_read_in_dead_code_is_evaluated(tmp_path):
    assert "variable 'x' may not be assigned at this point" in _refusal(tmp_path, '''
        def f(flag: bool) -> None:
            if flag:
                x = 1
            never(x)
        ''')


def test_an_argument_is_asked_at_one_type(tmp_path):
    assert "ctx.bind takes an argument at two types" in _refusal(
        tmp_path, "two_types(1)")


def test_a_bound_generator_expression_lives_as_long_as_the_block(tmp_path):
    _, said = _front(tmp_path, '''
        def f(o: int | None, xs: list[int]) -> None:
            for i in range(2):
                if o is not None:
                    total(x + o for x in xs)
                o = None


        def g(xs: list[int]) -> None:
            k = 0
            while k < 2:
                total(x * k for x in xs)
                k += 1


        def nested(o: int | None, xs: list[int]) -> None:
            for i in range(2):
                if o is not None:
                    # The block's variable is handed to a block inside it.
                    total_inside(x + o for x in xs)
                o = None
        ''')
    assert said == []


def test_base_initializers_run_in_order_through_blocks(tmp_path):
    main = '''
        class A:
            a: int

            def __init__(self, a: int) -> None:
                self.a = a


        class B:
            b: int

            def __init__(self, b: int) -> None:
                self.b = b


        class C(A, B):
            def __init__(self) -> None:
                run({}.__init__(self, 1))
                run({}.__init__(self, 2))
        '''
    assert _front(tmp_path, main.format("A", "B"))[1] == []
    [swapped] = _front(tmp_path, main.format("B", "A"))[1]
    assert "out of declaration order ('A' after 'B'" in swapped


def test_a_block_that_always_raises_ends_the_code_around_it(tmp_path):
    _, said = _front(tmp_path, '''
        def f(n: int) -> int:
            if n > 0:
                return n
            fail()


        def g(n: int) -> int:
            decided()
            return "never reached"
        ''')
    assert said == []


@pytest.mark.parametrize("returns, body", [
    ("int", "return show(n)"), ("int", "fail()\n    return show(n)"),
    ("int | None", "return show(n)"),
    ("Iterator[int]", "yield n\n    return show(n)")])
def test_a_macro_without_a_result_gives_no_value_to_return(
        tmp_path, returns, body):
    refused = _refusal(tmp_path, "from typing import Iterator\n"
                       f"def f(n: int) -> {returns}:\n    {body}\n")
    assert "call macro 'show' gives no value to return" in refused


def test_an_error_after_a_block_is_the_callers_own(tmp_path):
    # Pasted code keeps its place and gets no macro's name.
    refused = _refusal(tmp_path, '''
        def f(n: int) -> None:
            show(n)
            lent(n.missing)
        ''')
    assert "in the expansion" not in refused


def test_a_block_macro_called_in_an_argument_is_no_statement(tmp_path):
    # `run` makes a statement of its argument, which stays an argument.
    refused = _refusal(tmp_path, "def f() -> None:\n    run(clamp(12))\n")
    assert "call macro 'clamp' expands to statements" in refused


@pytest.mark.parametrize("statement", [
    "N = 1", "N += 1", "for N in [1]:\\n    pass", "N, g = 1, 2", "del N",
    "try:\\n    pass\\nexcept E as N:\\n    pass",
    "with g as N:\\n    pass", "match 1:\\n    case N:\\n        pass"])
def test_a_name_of_the_calling_code_is_not_called_an_argument(
        tmp_path, statement):
    mac = tmp_path / "count.py"
    mac.write_text(textwrap.dedent(f'''
        __tpy__ = {{"mod": "macro"}}
        from tpyc.macro_api import ast, call_macro


        @call_macro
        def count(ctx):
            return ast.block(ast.quote("{statement}", names={{
                "N": ctx.caller_ref("calls"), "g": ast.fresh_tmp("g"),
                "E": ctx.builtin("ValueError")}}))
        '''))
    refused = _refusal(tmp_path, '''
        from count import count
        calls = 0


        def f() -> None:
            count()
        ''')
    assert "call macro 'count' rebinds 'calls' of the calling code" in refused


@pytest.mark.parametrize("call, chain", [
    ("retyped", "'retyped'"),
    ("around", "'retyped', used by 'through', used by 'around'")])
def test_a_message_names_the_macros_and_their_own_names(tmp_path, call, chain):
    refused = _refusal(tmp_path, f"def f(n: int) -> None:\n    {call}(n)\n")
    assert ("reassignment to 'v': expected int, got str (in the expansion of "
            f"call macro {chain})") in refused


def test_a_result_of_another_type_is_the_macros(tmp_path):
    refused = _refusal(tmp_path,
                       "def f(n: int) -> str:\n    return clamp(n)\n")
    assert "expected str, got int" in refused
    assert refused.endswith("(in the expansion of call macro 'clamp')")


# An argument the macro bound has no name in the program: the message names
# neither the variable that holds it nor the macro.
@pytest.mark.parametrize("arg, said", [
    ("[]", "Cannot infer element type for empty list literal; add a type "
           "annotation (e.g., x: list[T] = [])"),
    ("{}", "Cannot infer types for empty dict literal; add a type "
           "annotation (e.g., d: dict[K, V] = {})"),
    ("set()", "Cannot infer element type for empty set; add a type "
              "annotation (e.g., s: set[T] = set())"),
    ("[1, 'a']", "List literal has mixed types: element 2 is str"),
    ("None or None",
     "Cannot infer type for the argument: assigned None but never assigned a "
     "concrete value; add a type annotation (e.g., x: T | None = None)"),
    ("Cell()", "Cannot infer type argument T for 'Cell'; add explicit type "
               "args (e.g., Cell[T]())"),
])
def test_an_error_of_an_argument_does_not_name_the_macro(tmp_path, arg, said):
    refused = _refusal(tmp_path, f'''
        class Cell[T]:
            xs: list[T]

            def __init__(self) -> None:
                self.xs = []


        def f() -> None:
            hold({arg})
        ''')
    assert said in refused
    assert "'args'" not in refused and "call macro" not in refused


def test_the_variable_of_an_argument_stands_where_the_argument_does(tmp_path):
    compiler, _ = _front(
        tmp_path, "def f() -> None:\n    hold(\n        [1])\n")
    [held] = [s for s in _statements(_function(compiler, "f").body)
              if isinstance(s, TpyVarDecl)]
    # `_front` puts a line of imports in front.
    assert (held.loc.line, held.loc.macros) == (4, ())


def test_a_field_missing_at_a_block_is_reported_at_the_call(tmp_path):
    _, said = _front(tmp_path, '''
        class C:
            n: int

            def __init__(self) -> None:
                show(1)
        ''')
    [line] = said
    # The class body starts at line 3: a line of imports, an empty one.
    assert line.startswith("main.py:7: ")
    assert "field 'n' is not initialized before the constructor" in line
    assert "call macro" not in line


@pytest.mark.parametrize("error", [SemanticError, CodeGenError])
def test_an_error_of_either_half_names_the_macro(error):
    at = SourceLocation(3, macros=("work",))
    assert error("no", at).format("a.py") == (
        "a.py:3: error: no (in the expansion of call macro 'work')")


def test_a_name_the_program_writes_is_shown_as_written(tmp_path):
    refused = _refusal(tmp_path, '''
        def f(n: int) -> None:
            __tpy_m_x = []
            show(n)
        ''')
    assert "list '__tpy_m_x'" in refused and "in the expansion" not in refused


@pytest.mark.parametrize("body, said", [
    ("hold([])", "Cannot infer element type for empty list literal"),
    ("hold((lambda: 1) if n else (lambda: 2))", "types cannot be inferred"),
    ("quoted((w := 3), n, src='if Y:\\n    print(X)')\n    print(w)",
     "variable 'w' may not be assigned"),
    ("recalled(abs(n))", "call macro 'show' expands to statements"),
])
def test_the_limits_of_a_bound_argument_are_errors(tmp_path, body, said):
    assert said in _refusal(tmp_path, f"def f(n: int) -> None:\n    {body}\n")


def test_the_statements_of_a_block_are_read_once(tmp_path):
    compiler, _ = _front(tmp_path,
                         "def f(n: int) -> None:\n    from_iterator(n)\n")
    [block] = _blocks(compiler, "f")
    assert len(block.body) == 2


@pytest.mark.parametrize("call, said", [
    ("emptied()", "macro 'emptied': ast.block takes a list of statements"),
    ("valued(1)",
     "macro 'valued': ast.block takes an expression as its result"),
    ("raising()", "macro raised KeyError: 'k'"),
    ("no_value()",
     "'no_value' must return an expression or an ast.block, got None"),
    ("a_list()", "must return an expression or an ast.block, got a list"),
    ("an_int()", "must return an expression or an ast.block, got an int"),
    ("a_macro_value()",
     "must return an expression or an ast.block, got something else"),
])
def test_what_a_macro_gives_wrong_is_an_error_at_the_call(tmp_path, call, said):
    refused = _refusal(tmp_path, f"def f() -> None:\n    {call}\n")
    assert said in refused and ":3: error:" in refused


def test_a_block_ends_with_the_arm_sema_drops(tmp_path):
    compiler, _ = _front(tmp_path, '''
        def f(n: int) -> None:
            if n is None:
                show(n)
        ''')
    entry = next(m for m in compiler.modules.values() if m.is_entry_point)
    assert compiler.generate_module_sources(entry)


def test_a_field_read_before_a_block_sets_it_warns(tmp_path):
    _, said = _front(tmp_path, '''
        class C:
            n: int

            def __init__(self) -> None:
                quoted(self, self.get(), src="X.n = Y")

            def get(self) -> int:
                return self.n
        ''')
    [line] = said
    assert "method called in __init__ before all fields are init" in line


def test_a_block_stands_for_its_statements_in_a_constructor(tmp_path):
    main = textwrap.dedent(_OWNED) + textwrap.dedent('''
        class Base:
            def __init__(self) -> None:
                run(print(1))

            def __del__(self) -> None:
                run(print(2))


        class C(Base):
            r: R
            n: int

            def __init__(self) -> None:
                run(super().__init__())
                quoted(self, {}, src={!r})

            def get(self) -> int:
                return self.n

            def __del__(self) -> None:
                run(super().__del__())


        class Count:
            n: int

            def __init__(self) -> None:
                self.n = 0

            def __iter__(self) -> "Count":
                return self

            def __next__(self) -> int:
                quoted(self.n, src="if X > 3:\\n    raise StopIteration")
                self.n += 1
                return self.n
        ''')
    assert _front(tmp_path, main.format("R(1)", "X.r = Y\nX.n = 1"))[1] == []
    refused = _refusal(tmp_path, main.format("R(1)", "if 1 > 0:\n    X.r = Y"))
    assert "field 'r' of type 'R' has no default constructor" in refused


@pytest.mark.parametrize("main", [
    "show(1)",
    "if __name__ == '__main__':\n    show(1)",
    "def f[T](x: T) -> None:\n    show(1)",
    "class C[T]:\n    v: T\n\n    def m(self) -> None:\n        show(1)",
    "class C:\n    @staticmethod\n    def m() -> None:\n        show(1)",
    "def f() -> None:\n    def g() -> None:\n        show(1)",
    "from typing import Iterator\n\n\n"
    "def f() -> Iterator[int]:\n    show(1)\n    yield 1",
    "async def f() -> None:\n    show(1)",
])
def test_every_block_is_refused_before_code_generation(tmp_path, main):
    compiler, _ = _front(tmp_path, main)
    entry = next(m for m in compiler.modules.values() if m.is_entry_point)
    with pytest.raises(CodeGenError, match="call macro 'show' expands to"):
        compiler.generate_module_sources(entry)


def test_a_kept_generator_expression_read_in_an_else(tmp_path):
    # Written after the handler, so read after its rebind, though the two
    # never both run: BUGS.md#genexpr-kept-scan-exclusive-paths.
    refused = _refusal(tmp_path, '''
        def f(xs: list[int], k: int | None) -> None:
            if k is None:
                return
            g = (x * k for x in xs)
            try:
                print(1)
            except ValueError:
                k = None
            else:
                print(sum(g))
        ''')
    assert "'k' is narrowed here, but this generator expression" in refused
