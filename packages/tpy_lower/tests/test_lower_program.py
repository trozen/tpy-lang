"""Whole programs as THIR: what each construct of a body becomes, which functions
come in, and what is refused."""

from __future__ import annotations

import ast
import re
from collections import Counter
from collections.abc import Callable, Iterator, Sequence
from dataclasses import fields
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from tpy_lower import MissingFact, NotSupported, Refused, lower, sema
from tpy_lower.bodies.statements import declared
from tpy_lower.errors import Unlowered
from tpy_lower.sema import bodies
from tpy_lower.sema.syntax import FORMS, WORDS, only
from tpy_thir import LocalKind, Program, Unit, check, index_of, to_text
from tpyc import get_lib_dir
from tpyc.compilation_context import activate_compiler
from tpyc.compiler import Compiler
from tpyc.parse.nodes import (
    ImportRecord, SourceLocation, TpyBoolLiteral, TpyCall, TpyExpr, TpyFunction, TpyIf,
    TpyIntLiteral, TpyModule, TpyName, TpyPassStmt, TpyStmt, TpyVarDecl,
)
from tpyc.prescan import LiteralConstant, literal_constant
from tpyc.sema.arg_binding import Slot, SlotKind
from tpyc.sema.settled import Missing
from tpyc.typesys import INT8

LIB = Path(__file__).parents[3] / "tests" / "new_thir" / "lib"
HEAD = "from testlib import *\nfrom tpy import *\n"
Lower = Callable[..., Program]


@pytest.fixture
def lowered(tmp_path: Path) -> Lower:
    """A program on the minimal library, `more` its other modules. `spoil` changes
    what the analysis has decided about the user's module."""
    def run(source: str, real: bool = False,
            spoil: Callable[[TpyModule], None] = lambda _: None, **more: str) -> Program:
        for name, text in more.items():
            # The settings of a module come before everything else.
            head = "" if text.startswith("__tpy__") else HEAD
            (tmp_path / f"{name}.py").write_text(head + text)
        (tmp_path / "prog.py").write_text(HEAD + source)
        if real:
            (tmp_path / "testlib.py").write_text((LIB / "testlib.py").read_text())
        compiler = Compiler(tmp_path / "prog.py", default_int="int32",
                            lib_dirs=[get_lib_dir() / "tpy" if real else LIB])
        modules = compiler.compile()
        spoil(sema.entry(modules).ast)
        with activate_compiler(compiler):
            program = lower(modules)
        assert check(program) == ()
        return program
    return run


def expression(lowered: Lower, text: str, gives: str = "bool") -> str:
    p = lowered("G = 1\ndef g(n: int32) -> int32:\n    return n\n"
                "def h(a: int32, b: int32 = 5, c: int32 = 6) -> int32:\n    return a\n"
                f"def f(n: int32, m: int32, b: bool) -> {gives}:\n    return {text}\n")
    fn = next(f for f in p.functions if f.id.name == "f")
    found = to_text(fn.statements[0], p, fn)
    return re.sub(r"#\d+ ", "", found).removeprefix("return ").strip()


@pytest.mark.parametrize("text, gives, thir", [
    ("n + 1", "int32", "add[overflow](read n, 1:i32):i32"),
    ("n - m * 2", "int32", "sub[overflow](read n, mul[overflow](read m, 2:i32):i32):i32"),
    ("-n", "int32", "neg[overflow](read n):i32"),
    ("-1", "int32", "-1:i32"),
    ("G + 1", "int32", "add[overflow](read @G, 1:i32):i32"),
    ("not b", "bool", "not(read b):bool"),
    ("b and n < 1 or b", "bool", "or(and(read b, lt(read n, 1:i32):bool), read b)"),
    # The comparison that is written, whatever method sema picked for it.
    ("n < m", "bool", "lt(read n, read m):bool"),
    ("n <= m", "bool", "le(read n, read m):bool"),
    ("n > m", "bool", "gt(read n, read m):bool"),
    ("n >= m", "bool", "ge(read n, read m):bool"),
    ("n == m", "bool", "eq(read n, read m):bool"),
    ("n != m", "bool", "ne(read n, read m):bool"),
    ("b == True", "bool", "eq(read b, True:bool):bool"),
    ("1 < 2 < n", "bool", "and(lt(1:i32, 2:i32):bool, lt(2:i32, read n):bool)"),
    ("h(1)", "int32", "call h(1:i32, 5:i32, 6:i32)"),
    ("h(1, c=2)", "int32", "call h(1:i32, 5:i32, 2:i32)"),
    ("h(c=1, a=2, b=3)", "int32", "call h(2:i32, 3:i32, 1:i32) order [2, 0, 1]"),
    # An omitted default stands last, wherever its parameter does.
    ("h(c=1, a=2)", "int32", "call h(2:i32, 5:i32, 1:i32) order [2, 0, 1]"),
    ("h(b=G, a=n)", "int32", "call h(read n, read @G, 6:i32) order [1, 0, 2]"),
    ("h(a=1, b=2, c=3)", "int32", "call h(1:i32, 2:i32, 3:i32)"),
    ("h(g(1), c=g(3), b=G)", "int32",
     "call h(call g(1:i32), read @G, call g(3:i32)) order [0, 2, 1]"),
])
def test_expressions(lowered: Lower, text: str, gives: str, thir: str) -> None:
    assert expression(lowered, text, gives) == thir


def test_the_middle_of_a_chain_runs_once(lowered: Lower) -> None:
    def chain(text: str) -> str:
        return " ".join(expression(lowered, text).split())

    # What cannot change is read again, nothing else is.
    assert chain("1 < n < g(2)") == (
        "and(lt(1:i32, read n):bool, lt(read n, call g(2:i32)):bool)")
    assert chain("n < 2 < G") == "and(lt(read n, 2:i32):bool, lt(2:i32, read @G):bool)"
    assert chain("n < G < 3") == (
        "block { _h0 = read @G => and(lt(read n, read _h0):bool, lt(read _h0, 3:i32):bool) }")
    # Each middle runs only after the comparison before it held.
    assert chain("1 < g(2) < g(3) < n") == (
        "block { _h0 = call g(2:i32) => and(lt(1:i32, read _h0):bool, block { "
        "_h1 = call g(3:i32) => and(lt(read _h0, read _h1):bool, lt(read _h1, read n):bool) }) }")
    # What stands on the left runs before the middle, as a step of its own.
    assert chain("G < g(2) < 3") == (
        "block { _h0 = read @G _h1 = call g(2:i32) => "
        "and(lt(read _h0, read _h1):bool, lt(read _h1, 3:i32):bool) }")
    assert chain("n + 1 < g(2) < 3 < g(4) < 5") == (
        "block { _h0 = add[overflow](read n, 1:i32):i32 _h1 = call g(2:i32) => "
        "and(lt(read _h0, read _h1):bool, and(lt(read _h1, 3:i32):bool, "
        "block { _h2 = call g(4:i32) => "
        "and(lt(3:i32, read _h2):bool, lt(read _h2, 5:i32):bool) })) }")
    # Nothing follows the left one that has to wait for it.
    assert chain("g(1) < 2 < n") == "and(lt(call g(1:i32), 2:i32):bool, lt(2:i32, read n):bool)"


def test_a_hidden_variable_has_a_name_of_its_own(lowered: Lower) -> None:
    p = lowered("G = 1\ndef f(_h0: int32) -> bool:\n    return _h0 < G < 3\n")
    [hidden] = next(f for f in p.functions if f.id.name == "f").locals
    assert (hidden.name, hidden.kind) == ("__h0", LocalKind.HIDDEN)


def test_a_default_that_is_no_constant_number_is_refused(lowered: Lower) -> None:
    with pytest.raises(Refused, match="5: a default that is no number and no bool"):
        lowered("def f(n: int32 = int32(5)) -> None:\n    pass\nf()\n", real=True)


def test_statements(lowered: Lower) -> None:
    p = lowered("""\
def f(n: int32) -> int32:
    "Says nothing."
    x = 1
    while n > 0:
        if n == 2:
            x += n
        elif n == 3:
            pass
        else:
            f(x)
        n -= 1
    return x
""")
    fn = next(f for f in p.functions if f.id.name == "f")
    assert re.sub(r"#\d+ ", "", to_text(fn, p)) == """\
fn f(n: i32) -> i32
  locals x: i32
  x = 1:i32
  while gt(read n, 0:i32):bool
    if eq(read n, 2:i32):bool { x = add[overflow](read x, read n):i32 }
    else if eq(read n, 3:i32):bool { }
    else { expr call f(read x) }
    n = sub[overflow](read n, 1:i32):i32
  return read x
  lines 0-1: 5, 2-5: 6, 6-9: 7, 10-13: 8, 14-17: 9, 18-20: 12, 21-24: 13, 25-26: 14
"""


def test_what_the_program_reaches(lowered: Lower) -> None:
    p = lowered("from part import used\ndef own() -> None:\n    pass\nprint(used(1))\n",
                part="def used(n: int32) -> int32:\n    return inner(n)\n"
                     "def inner(n: int32) -> int32:\n    return n\n"
                     "def unused(x: list[int32]) -> None:\n    pass\n")
    names = [(f.id.module, f.id.name, f.id.overload) for f in p.functions]
    assert names[0] == ("__main__", "__init__", 0)
    assert sorted(names[1:]) == [("__main__", "own", 0), ("part", "inner", 0), ("part", "used", 0),
                                 ("testlib", "print", 0)]
    assert [m.name for m in p.modules if m.code is not None] == ["__main__"]


def test_a_default_belongs_to_the_module_of_its_function(lowered: Lower) -> None:
    p = lowered("from part import g\ndef f() -> int32:\n    return g()\n",
                part="def g(n: int32 = -7, b: bool = True) -> int32:\n    return n\n")
    assert "(#0 -7:i32, #1 True:bool)" in to_text(
        next(f for f in p.functions if f.id.name == "f"), p)


def test_a_function_may_be_called_as_the_code_of_a_module(lowered: Lower) -> None:
    p = lowered("def __init__() -> None:\n    print(1)\n__init__()\n")
    assert len({f.id for f in p.functions if f.id.name == "__init__"}) == 2
    assert all(f.result == Unit() for f in p.functions if f.id.module == "__main__")
    assert index_of(p).functions[next(m.code for m in p.modules if m.code)].params == ()


F = "def f(n: int32, b: bool) -> None:\n    "


@pytest.mark.parametrize("source, what", [
    (F + "for i in [1, 2]:\n        pass\n", "a `for` loop over anything but `range(..)`"),
    (F + "for c in 'ab':\n        pass\n", "a `for` loop over anything but `range(..)`"),
    (F + "for k, i in enumerate(range(n)):\n        pass\n",
     "a `for` loop over anything but `range(..)`"),
    (F + "for i in range(n):\n        pass\n    else:\n        n = 1\n", "a `for` with `else`"),
    (F + "x = range(3)\n", "the type Range[int32]"),
    ("from tpy import int64\ndef f(n: int64) -> None:\n    for i in range(n):\n        pass\n",
     "the type int64"),
    (F + "while b:\n        pass\n    else:\n        n = 1\n", "a `while` with `else`"),
    (F + "x = 1 if b else 2\n", "`a if c else b`"),
    (F + "n // 2\n", "the operator //"),
    (F + "n % 2\n", "the operator %"),
    (F + "n & 2\n", "the operator &"),
    (F + "n //= 2\n", "the operator //"),
    (F + "~n\n", "the operator ~"),
    (F + "if n:\n        pass\n", "the truth of anything but a bool"),
    (F + "x = not n\n", "the truth of anything but a bool"),
    (F + "x = b and not n\n", "the truth of anything but a bool"),
    (F + "x = n and 1\n", "the truth of anything but a bool"),
    (F + "x = 'a'\n", "the type str"),
    (F + "x: int32 | None = None\n", "an Optional"),
    (F + "x = 1.5\n", "the type float"),
    (F + "x = [1]\n", "the type Array[int32, 1]"),
    (F + "x = (1, 2)\n", "a tuple"),
    (F + "assert b\n", "an `assert`"),
    (F + "raise ValueError()\n", "a `raise`"),
    ("class A:\n    pass\n", "a class"),
    ("def f[T](x: T) -> T:\n    return x\n", "a generic function"),
    ("def f(x: list[int32]) -> None:\n    pass\n", "the type list[int32]"),
    ("type A = int32\n", "a type alias"),
    ("from typing import Iterator\ndef f() -> Iterator[int32]:\n    yield 1\n", "a generator"),
    ("async def f() -> None:\n    pass\n", "an async function"),
    (F + "x, n = n, 1\n", "unpacking"),
    ("from typing import Final\nX: Final = 1\n", "Final"),
    (F + "def g() -> None:\n        pass\n", "a `def` inside another statement"),
    (F + "del n\n", "a `del`"),
    (F + "while (x := 1) < n:\n        pass\n", "`:=`"),
    (F + "x = print(1)\n", "a variable without a value (None)"),
    ("X: None = None\n", "a variable without a value (None)"),
    # The first of the two has no place of its own: it stands where the value does.
    ("a = b = 1.5\n", "the type float"),
    ('from tpy.extern import export\n@export(binding="C")\ndef f(n: int32) -> int32:\n'
     "    return n\n", "an exported function"),
    ("@dispatch\ndef f(a: int32) -> int32:\n    return 1\n"
     "@dispatch\ndef f(a: bool) -> int32:\n    return 2\n", "an overloaded function"),
])
def test_everything_else_is_refused_at_its_line(lowered: Lower, source: str,
                                                what: str) -> None:
    with pytest.raises(Refused) as refused:
        lowered(source, real=True)
    module, first = refused.value.problems[0]
    assert module == "__main__"
    assert str(first) == f"{what} is not supported yet"
    # The `def` stands a line after its decorator.
    assert first.line == (
        5 if "@export" in source
        else 4 if source.startswith((F, "from", "@")) else 3)


def test_every_problem_is_told(lowered: Lower) -> None:
    with pytest.raises(Refused) as refused:
        lowered(F + "n // 2\n    n % 2\n\ndef g() -> None:\n    x = 'a'\n", real=True)
    assert {e.line for _, e in refused.value.problems} == {4, 5, 8}


def test_what_a_condition_has_says_nothing_about_its_statements(lowered: Lower) -> None:
    with pytest.raises(Refused) as refused:
        lowered(F + "if n:\n        n // 2\n    else:\n        n % 2\n"
                    "    while n:\n        n & 2\n"
                    "    for i in range(n // 2, n % 2, n & 2):\n        n // 2\n", real=True)
    assert [(e.line, str(e).split()[2]) for _, e in refused.value.problems] == [
        (4, "of"), (5, "//"), (7, "%"), (8, "of"), (9, "&"),
        (10, "//"), (10, "%"), (10, "&"), (11, "//")]


def test_a_type_without_a_declaration_is_named(lowered: Lower) -> None:
    with pytest.raises(Refused) as refused:
        lowered("from tpy import int64\ndef f() -> None:\n    x: int64 = 3\n")
    [(_, problem)] = refused.value.problems
    assert isinstance(problem, MissingFact)
    assert problem.line == 5 and "tpy.int64" in problem.fact


# What the analysis noted of the literal 5, and what the reader makes of it.
SPOILED: dict[str, tuple[Callable[[list[Any]], list[Any]], str]] = {
    "nothing": (lambda records: [], "settled type of a value"),
    "broken": (lambda records: [(*r, e._replace(type=Missing("broken"))) for *r, e in records],
               "settled type of a value"),
    "two": (lambda records: [*records, *((*r, e._replace(type=INT8)) for *r, e in records)],
            "single settled type of a value"),
}


@pytest.mark.parametrize("line", ["x = 5", "return 5", "f(5)", "n < 5", "5 == n", "n < 5 < n",
                                  "n * 5", "n += 5", "x = 2 + 3", "f(-(-5))"])
@pytest.mark.parametrize("why", SPOILED)
def test_a_literal_without_one_type_is_an_error_at_its_line(lowered: Lower, line: str,
                                                            why: str) -> None:
    def spoil(m: TpyModule) -> None:
        records = m.settled_types.by_source
        [five] = [e for e in records.keys() if literal_constant(e) == LiteralConstant(False, 5)]
        records[five] = SPOILED[why][0](records[five])

    source = f"def f(n: int32) -> int32:\n    {line}\n    return n\n"
    lowered(source)
    assert told(lowered, source, spoil=spoil) == [
        f"__main__:4: internal: no {SPOILED[why][1]} (from the analysis)"]


def test_a_module_that_runs_code_is_refused(lowered: Lower) -> None:
    with pytest.raises(Refused, match="an import of part, a module with code of its own"):
        lowered("import part\n", part="print(1)\n")


def test_a_call_that_makes_an_object_is_refused(lowered: Lower) -> None:
    def problems(source: str, **how: bool) -> list[str]:
        with pytest.raises(Refused) as refused:
            lowered(source, **how)
        return [f"{e.line}: {e}" for _, e in refused.value.problems]

    assert problems("class A:\n    def __init__(self) -> None:\n        pass\nA()\n") == [
        "3: a class is not supported yet",
        "6: a call of a generic function or a class is not supported yet"]
    assert problems("def f() -> None:\n    bytearray(b'a')\n", real=True) == [
        "4: a call of bytearray.__init__ is not supported yet"]


def refused(lowered: Lower, source: str) -> Sequence[tuple[str, Unlowered]]:
    with pytest.raises(Refused) as e:
        lowered(source, real=True)
    return e.value.problems


def told(lowered: Lower, source: str, **more: Any) -> list[str]:
    """The errors: module, line and text of each."""
    with pytest.raises(Refused) as refused:
        lowered(source, **more)
    return [f"{m}:{e.line}: {str(e).removesuffix(' is not supported yet')}"
            for m, e in refused.value.problems]


def test_a_name_is_a_function_or_a_variable(lowered: Lower) -> None:
    assert told(lowered, "def f() -> None:\n    pass\nf()\nf = 3\nprint(f)\n") == [
        "__main__:6: f, a function and a variable,"]


def test_a_name_that_is_bound_twice_is_found_wherever_it_is(lowered: Lower) -> None:
    f = "def f() -> int32:\n    return 1\n"
    for source, line in (("if f() < 2:\n    f = 3\n", 6), ("while f() < 1:\n    if f() < 1:\n"
                                                        "        f = 3\n", 7)):
        assert told(lowered, f + source) == [f"__main__:{line}: f, a function and a variable,"]
    # Once, however many statements bind it.
    assert told(lowered, f + "if f() < 2:\n    f = 3\nelse:\n    f = 4\n") == [
        "__main__:6: f, a function and a variable,"]
    # An import binds a name as `def` does, also under another one.
    part = {"part": "def g() -> int32:\n    return 1\n"}
    for source, name in (("from part import g\ng = 3\n", "g"),
                         ("from part import g as h\nif h() < 2:\n    h = 3\n", "h"),
                         ("import part\npart = 3\n", "part"),
                         ("import part as p\np = 3\n", "p")):
        [error] = told(lowered, source, **part)
        assert error.endswith(f"{source.count(chr(10)) + 2}: {name}, an imported name and a "
                              "variable,")
    # A star import writes no name out: a variable may have one of them.
    lowered("print(1)\nprint = 3\n")


def test_an_import_without_a_line() -> None:
    """A frontend plugin adds one that its source does not have."""
    file: Any = SimpleNamespace(ast=SimpleNamespace(import_records=[
        ImportRecord(loc=None, from_module="part", names=(("g", "h"),)),
        ImportRecord(loc=None, modules=(("a.b", None),))]))
    assert list(sema.imported_names(file)) == [("h", 0), ("a", 0)]


def test_every_place_is_told_once_and_no_other_is_left_out(lowered: Lower) -> None:
    f = "def f(n: int32) -> int32:\n    return n // 2\n"
    assert told(lowered, "from part import f as g\ng(1)\n" + f, part="\n\n" + f, real=True) == [
        "__main__:6: the operator //", "part:6: the operator //"]


def test_a_variable_that_a_refused_statement_binds(lowered: Lower) -> None:
    """It is one of the program's own module, not an imported one."""
    loop = "__main__:3: a `for` loop over anything but `range(..)`"
    assert told(lowered, "for i in [1, 2]:\n    pass\nj = i\n", real=True) == [
        loop, "__main__:5: the variable i"]
    # Its body is read all the same, and what is bound there is known.
    assert told(lowered, "for i in [1, 2]:\n    j = 1\nprint(j)\n", real=True) == [loop]


@pytest.mark.parametrize("line", [
    "x = 2147483647 + 1", "x = -2147483649", "print(n < 3000000000)", "n * 2147483648",
    "print(2147483647 * 2 > n)"])
def test_a_large_number_is_named(lowered: Lower, line: str) -> None:
    [(_, problem)] = refused(lowered, F + line + "\n")
    assert (problem.line, str(problem)) == (
        4, "a whole number outside int32 is not supported yet")


def test_a_type_that_is_written_is_named(lowered: Lower) -> None:
    assert told(lowered, F + "x: int64 = 3000000000\n", real=True) == [
        "__main__:4: the type int64"]
    assert "__main__:4: the type int" in told(lowered, F + "x: int = 3000000000\n", real=True)


def test_a_store_of_a_variable_without_a_type_is_an_error(lowered: Lower) -> None:
    f = "def f() -> None:\n    global X\n    X = g(1)\n"
    g = "def g(n: int32) -> int32:\n    return n\n"
    assert told(lowered, "from part import f\nf()\n", part="X: int32\n" + g + f) == [
        "part:8: X, a variable of an imported module,"]
    # In the program's own module it has one.
    lowered("X: int32\n" + g + f + "f()\n")
    # What is told of the variable is not told of each store again; of the value it is.
    assert told(lowered, "from tpy import int64\nX: int64 = 1\n"
                "def f() -> None:\n    global X\n    X = 2\n") == [
        f"__main__:{line}: internal: no declaration of tpy.int64 (from the library)"
        for line in (4, 7)]
    assert told(lowered, "X: int64 = 1\ndef f() -> None:\n    global X\n    X += 1\n",
                real=True) == ["__main__:3: the type int64", "__main__:6: the type int64"]


def test_a_variable_without_a_value_is_told_once(lowered: Lower) -> None:
    for source in ("x = print(1)\n", "def f() -> None:\n    x = print(1)\n"):
        [error] = told(lowered, source)
        assert error.endswith(": a variable without a value (None)")


def test_a_read_of_a_variable_of_an_imported_module_is_an_error(lowered: Lower) -> None:
    assert "part:5: X, a variable of an imported module," in told(
        lowered, "from part import f\nf()\n",
        part="X: int32\ndef f() -> int32:\n    return X\n")


def test_a_return_of_a_call_without_a_result(lowered: Lower) -> None:
    p = lowered("def g() -> None:\n    pass\ndef f() -> None:\n    return g()\n")
    fn = next(f for f in p.functions if f.id.name == "f")
    assert re.sub(r"#\d+ ", "", to_text(fn, p)).splitlines()[1:3] == ["  expr call g()", "  return"]


def test_how_a_native_function_is_spelled_is_no_business_of_thir(lowered: Lower) -> None:
    lowered("from tpy.extern import native\n@native\ndef g(n: int32) -> None: ...\n"
            "@native\ndef __init__(n: int32) -> None: ...\ng(1)\n__init__(1)\n", real=True)
    lowered("from part import g\ng()\n",
            part='__tpy__ = {"includes": ["a.h"]}\ndef g() -> None:\n    pass\n')


def test_every_kind_of_node_has_words() -> None:
    def below(c: type) -> set[type]:
        return {c}.union(*map(below, c.__subclasses__()))

    kinds = below(TpyExpr) | below(TpyStmt)
    assert len(kinds) > 50
    assert kinds - {TpyExpr, TpyStmt} == {k for k in WORDS if k is not TpyFunction}
    # No name of a class or a field, or of a renamed one.
    assert not [w for w in (*WORDS.values(), *FORMS.values()) if "Tpy" in w or "_" in w]
    for kind, name in FORMS:
        assert name in {f.name for f in fields(kind)}, (kind, name)


def test_a_form_without_words_is_one_of_its_construct() -> None:
    node = TpyIf(TpyBoolLiteral(True), [], [], loc=SourceLocation(3), decided=True)
    with pytest.raises(NotSupported, match="^this form of an `if` is not supported yet$"):
        only(node, "condition", "then_body", "else_body")
    call = TpyCall(TpyName("f"), [], double_star_unpack=TpyName("d"))
    with pytest.raises(NotSupported, match=r"^a call with `\*\*` is not supported yet$"):
        only(call, "func", "args")


# ------------------------------------------------------- how often one looks

class Counted(list[TpyStmt]):
    """Statements that count how many of them are handed out."""
    handed = 0

    def __iter__(self) -> Iterator[TpyStmt]:
        for s in super().__iter__():
            self.handed += 1
            yield s

    def __reversed__(self) -> Iterator[TpyStmt]:
        for s in super().__reversed__():
            self.handed += 1
            yield s

    def __getitem__(self, k: Any) -> Any:
        found = super().__getitem__(k)
        self.handed += len(found) if isinstance(k, slice) else 1
        return found


@pytest.mark.parametrize("lines", [True, False])
def test_each_statement_is_looked_at_a_few_times(lines: bool) -> None:
    """Also where many declarations stand before the statement whose line they take."""
    body = Counted([*(TpyVarDecl(f"x{k}", None, None, loc=SourceLocation(k + 1) if lines else None)
                      for k in range(200)), TpyPassStmt(loc=SourceLocation(500))])
    found = list(declared(body))
    assert [line for _, line in found] == ([*range(1, 201)] if lines else [500] * 200)
    assert body.handed <= 3 * len(body)


def test_the_names_of_a_module_are_found_once(lowered: Lower,
                                              monkeypatch: pytest.MonkeyPatch) -> None:
    looked: Counter[int] = Counter()
    find = bodies.bound_names_in

    def counted(body: list[TpyStmt], *rest: Any) -> Any:
        looked[id(body)] += 1
        return find(body, *rest)

    monkeypatch.setattr(bodies, "bound_names_in", counted)
    names = [f"X{k}" for k in range(20)]
    part = ("".join(f"{x}: int32\n" for x in names) + "def f() -> None:\n"
            + "".join(f"    global {x}\n    {x} = 1\n" for x in names))
    assert len(told(lowered, "from part import f\nf()\n", part=part)) == 20
    assert looked and max(looked.values()) == 1


def test_the_names_of_a_call_are_looked_up_once() -> None:
    class Names(tuple[str, ...]):
        def index(self, *_: Any) -> int:
            raise AssertionError("looks at every name for each parameter")

    names = Names(f"n{k}" for k in range(20))
    slots = tuple(Slot(SlotKind.KEYWORD, name=n) for n in reversed(names))
    fi = SimpleNamespace(params=[SimpleNamespace(default_expr=None) for _ in names])
    values = [TpyIntLiteral(k) for k in range(20)]
    call = TpyCall(TpyName("f"), values)
    call.binding = SimpleNamespace(slots=slots, at=tuple(reversed(range(20))), keywords=names)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(bodies, "callee", lambda e: fi)
        found = sema.arguments(call)
    assert [(a.value, a.turn) for a in found] == [(values[k], 20 + k) for k in reversed(range(20))]


def loops(lowered: Lower, body: str, head: str = "", **how: Any) -> str:
    """The THIR of `f` with these statements."""
    p = lowered(head + "def f(n: int32) -> None:\n    " + body, **how)
    fn = next(f for f in p.functions if f.id.name == "f")
    return re.sub(r"#\d+ ", "", to_text(fn, p)).split("\n", 1)[1].split("  lines ")[0]


@pytest.mark.parametrize("real", [False, True])
def test_a_loop_over_numbers(lowered: Lower, real: bool) -> None:
    for written, source in (("n", "0:i32 .. read n step 1:i32"),
                            ("2, n", "2:i32 .. read n step 1:i32"),
                            ("n, 2, -n", "read n .. 2:i32 step neg[overflow](read n):i32"),
                            ("n, 0, -1", "read n .. 0:i32 step -1:i32")):
        assert loops(lowered, f"for i in range({written}):\n        if i < 2:\n"
                     "            continue\n        break\n", real=real) == f"""\
  locals i: i32
  foreach i count {source}
    if lt(read i, 2:i32):bool {{ continue }}
    break
"""


def test_a_loop_is_known_by_what_it_calls(lowered: Lower) -> None:
    """Not by how that is written."""
    found = loops(lowered, "for i in range(n):\n        pass\n")
    assert loops(lowered, "for i in builtins.range(n):\n        pass\n",
                 "import builtins\n") == found
    assert loops(lowered, "for i in count(n):\n        pass\n",
                 "from builtins import range as count\n") == found
    # One of the program itself is a function like any other.
    own = "def range(n: int32) -> int32:\n    return n\n"
    assert "expr call range(read n)" in loops(lowered, "range(n)\n", own)
    assert told(lowered, "def range(n: int32) -> Own[list[int32]]:\n    return [n]\n"
                "def f(n: int32) -> None:\n    for i in range(n):\n        pass\n",
                real=True)[-1].endswith("a `for` loop over anything but `range(..)`")


def test_a_loop_over_a_variable_of_the_module_counts_in_a_hidden_one(lowered: Lower) -> None:
    assert loops(lowered, "global G\n    for G in range(n):\n        print(G)\n", "G = 1\n") == """\
  locals _h0: i32
  foreach _h0 count 0:i32 .. read n step 1:i32
    @G = read _h0
    expr call print(read @G)
"""


def test_a_loop_over_a_variable_of_another_type_is_refused(lowered: Lower) -> None:
    assert told(lowered, "x = True\ndef f() -> None:\n    global x\n    for x in range(3):\n"
                "        pass\n") == ["__main__:6: a conversion from one type to another"]


def test_the_variable_of_a_loop_and_a_function_of_one_name(lowered: Lower) -> None:
    assert told(lowered, "def f() -> None:\n    pass\nf()\nfor f in range(3):\n    pass\n") == [
        "__main__:6: f, a function and a variable,"]


def test_one_place_knows_the_library_function_that_counts() -> None:
    """Every text of the packages that has its name in it."""
    found = []
    for path in sorted((Path(__file__).parents[2]).glob("tpy_*/tpy_*/**/*.py")):
        tree = ast.parse(path.read_text())
        docs = {id(n.body[0].value) for n in ast.walk(tree)
                if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef))
                and n.body and isinstance(n.body[0], ast.Expr)}
        for top in tree.body:
            for n in ast.walk(top):
                if (isinstance(n, ast.Constant) and isinstance(n.value, str)
                        and id(n) not in docs and re.search(r"\brange\b", n.value)):
                    found.append((path.name, getattr(top, "name", None), n.value))
    assert found == [
        # The text of Python's error, and a check of `<<` and `**`.
        ("does.py", None, "range() arg 3 must not be zero"),
        ("bodies.py", "counted", "range"),
        ("bodies.py", "counted", "a `for` loop over anything but `range(..)`"),
        ("nodes.py", "Check", "range")]
