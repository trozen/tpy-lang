"""Whole programs as THIR: what each construct of a body becomes, which functions
come in, and what is refused."""

from __future__ import annotations

import ast
import re
import shutil
from collections import Counter
from collections.abc import Callable, Iterator, Mapping
from dataclasses import fields, replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from tpy_lower import Invalid, MissingFact, NotSupported, Refused, lower, sema
from tpy_lower.bodies.statements import declared
from tpy_lower.sema import bodies
from tpy_lower.sema.syntax import FORMS, WORDS, only
from tpy_thir import (
    BigInt, Block, Bool, Bytes, Char, ClassId, Count, ExprStmt, FixedInt, Float, ForEach,
    Global, Local, LocalKind, Program, Store, Str, Unit, check, index_of, to_text, walk,
)
from tpyc import get_lib_dir
from tpyc.backend import is_users
from tpyc.compilation_context import activate_compiler
from tpyc.compiler import Compiler
from tpyc.parse.nodes import (
    ImportRecord, SourceLocation, TpyAugAssign, TpyBoolLiteral, TpyCall, TpyCoerce, TpyExpr,
    TpyExprStmt, TpyForEach, TpyFunction, TpyIf, TpyIntLiteral, TpyModule, TpyName, TpyPassStmt,
    TpyStmt, TpyVarDecl,
)
from tpyc.prescan import LiteralConstant, literal_constant
from tpyc.sema.arg_binding import Slot, SlotKind
from tpyc.sema.settled import Missing
from tpyc.typesys import INT8, INT64

LIB = Path(__file__).parents[3] / "tests" / "new_thir" / "lib"
HEAD = "from testlib import *\nfrom tpy import *\n"
Lower = Callable[..., Program]


@pytest.fixture
def lowered(tmp_path: Path) -> Lower:
    """A program on the minimal library, `more` its other modules and `libs` those of a library
    of its own. `spoil` changes what the analysis has decided about the main module."""
    def run(source: str, real: bool = False, library: Path = LIB,
            spoil: Callable[[TpyModule], None] = lambda _: None,
            libs: Mapping[str, str] = {}, **more: str) -> Program:
        users, others = tmp_path / "program", tmp_path / "libs"
        for folder, files in ((users, more), (others, libs)):
            # A test may ask for more than one program.
            shutil.rmtree(folder, ignore_errors=True)
            folder.mkdir()
            for name, text in files.items():
                # The settings of a module come before everything else.
                head = "" if text.startswith("__tpy__") else HEAD
                (folder / f"{name}.py").write_text(head + text)
        (users / "prog.py").write_text(HEAD + source)
        if real:
            (others / "testlib.py").write_text((LIB / "testlib.py").read_text())
        compiler = Compiler(users / "prog.py", default_int="int32",
                            lib_dirs=[others, get_lib_dir() / "tpy" if real else library])
        modules = compiler.compile()
        spoil(sema.entry(modules).ast)
        with activate_compiler(compiler):
            program = lower(modules, is_users)
        assert check(program) == (), check(program)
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


NUMBERS = ("def f(a: int64, n: int32, x: uint8, u: uint64, d: float, s: float32) -> {}:\n"
           "    return {}\n")


def of_numbers(lowered: Lower, text: str, gives: str) -> str:
    p = lowered(NUMBERS.format(gives, text))
    fn = next(f for f in p.functions if f.id.name == "f")
    found = re.sub(r"#\d+ ", "", to_text(fn.statements[0], p, fn))
    return found.removeprefix("return ").strip()


@pytest.mark.parametrize("text, gives, thir", [
    # The operands are converted to the type of the result, on either side.
    ("a + n", "int64", "add[overflow](read a, convert i64(read n)):i64"),
    ("n - a", "int64", "sub[overflow](convert i64(read n), read a):i64"),
    ("a + 1", "int64", "add[overflow](read a, 1:i64):i64"),
    ("d * n", "float", "mul(read d, convert f64(read n)):f64"),
    ("n * 2.5", "float", "mul(convert f64(read n), 2.5:f64):f64"),
    # Whole numbers are divided as they are: the quotient of two floats may be another.
    ("n / 2", "float", "truediv(read n, 2:i32):f64"),
    ("d / n", "float", "truediv[zero_division](read d, convert f64(read n)):f64"),
    # A divisor that is written is looked at here, and only one of -1 can overflow.
    ("n // n", "int32", "floordiv[overflow, zero_division](read n, read n):i32"),
    ("n // 7", "int32", "floordiv(read n, 7:i32):i32"),
    ("n // -1", "int32", "floordiv[overflow](read n, -1:i32):i32"),
    ("n % 7", "int32", "mod(read n, 7:i32):i32"),
    ("+a", "int64", "read a"),
    ("-d", "float", "neg(read d):f64"),
    # A value of a smaller type goes into a larger one as it is, else it is checked.
    ("n", "int64", "convert i64(read n)"),
    ("x + 1", "uint8", "convert checked u8(add[overflow](convert i32(read x), 1:i32):i32)"),
    ("int32(a)", "int32", "convert checked i32(read a)"),
    ("int64(n)", "int64", "convert i64(read n)"),
    ("int64(a)", "int64", "read a"),
    ("int32(d)", "int32", "convert checked i32(read d)"),
    ("float(n)", "float", "convert f64(read n)"),
    ("s", "float", "convert f64(read s)"),
    # A comparison takes both as the type of the method that the analysis picked.
    ("n < n", "bool", "lt(read n, read n):bool"),
    ("a < 1", "bool", "lt(read a, 1:i64):bool"),
    ("d < 2", "bool", "lt(read d, 2.0:f64):bool"),
    ("s == 1.5", "bool", "eq(read s, 1.5:f32):bool"),
    # Of two types it is the one that has every value of the other, a constant's own, too.
    ("a < n", "bool", "lt(read a, convert i64(read n)):bool"),
    ("n < d", "bool", "lt(convert f64(read n), read d):bool"),
    ("s < d", "bool", "lt(convert f64(read s), read d):bool"),
    ("x < 300", "bool", "lt(convert i32(read x), 300:i32):bool"),
    # Python's own arithmetic on constants.
    ("7 / 2", "float", "3.5:f64"),
    ("1.5 + 2", "float", "3.5:f64"),
    ("3", "float", "3.0:f64"),
    ("-7.5 % 2.0", "float", "0.5:f64"),
    ("-7.5 // 2.0", "float", "-4.0:f64"),
    ("+1.5", "float", "1.5:f64"),
    # It fails when it runs.
    ("1.0 / 0.0", "float", "truediv[zero_division](1.0:f64, 0.0:f64):f64"),
    # Rounded once, to the 24 bits of the type.
    ("0.1", "float32", "0.10000000149011612:f32"),
    ("9007199791611905", "float32", "9007200328482816.0:f32"),
])
def test_numbers(lowered: Lower, text: str, gives: str, thir: str) -> None:
    assert of_numbers(lowered, text, gives) == thir


@pytest.mark.parametrize("text, gives, what", [
    # The analysis refuses these: neither type has every value of the other.
    ("a == d", "bool", "a comparison of int64 and float"),
    ("n < u", "bool", "a comparison of int32 and uint64"),
    # Nor for a constant that is none of the other type.
    ("s == 16777217", "bool", "a comparison of float32 and int32"),
    ("u > -1", "bool", "a comparison of uint64 and int32"),
    ("bool(n)", "bool", "the truth of anything but a bool"),
    ("int32(n < 1)", "int32", "a conversion of bool to int32"),
    ("n ** 2", "int32", "the operator **"),
])
def test_what_numbers_cannot_do_yet(lowered: Lower, text: str, gives: str, what: str) -> None:
    [found] = told(lowered, NUMBERS.format(gives, text), real=True)
    assert found == f"__main__:4: {what}"


BIG = ("def f(a: int, b: int, n: int32, k: int32, i: int64, x: uint8, u: uint64, d: float, "
       "s: float32) -> {}:\n"
       "    return {}\n")


@pytest.mark.parametrize("text, gives, thir", [
    # A number of fixed size beside an `int` is one, a constant at once. That never fails.
    ("a + n", "int", "add(read a, convert int(read n)):int"),
    ("n - a", "int", "sub(convert int(read n), read a):int"),
    ("a * u", "int", "mul(read a, convert int(read u)):int"),
    ("a + 1", "int", "add(read a, 1:int):int"),
    ("a + 10000000000", "int", "add(read a, 10000000000:int):int"),
    ("-a", "int", "neg(read a):int"),
    ("+a", "int", "read a"),
    # Nothing is too large, but a divisor may be 0.
    ("a // b", "int", "floordiv[zero_division](read a, read b):int"),
    ("a // -1", "int", "floordiv(read a, -1:int):int"),
    ("a % n", "int", "mod[zero_division](read a, convert int(read n)):int"),
    ("a / n", "float", "truediv[overflow, zero_division](read a, convert int(read n)):f64"),
    ("a / b", "float", "truediv[overflow, zero_division](read a, read b):f64"),
    # A divisor that is known says nothing of how large the quotient is.
    ("a / 3", "float", "truediv[overflow](read a, 3:int):f64"),
    ("a / -1", "float", "truediv[overflow](read a, -1:int):f64"),
    ("n / 3", "float", "truediv(read n, 3:i32):f64"),
    ("n / k", "float", "truediv[zero_division](read n, read k):f64"),
    ("i / 3", "float", "truediv(read i, 3:i64):f64"),
    ("i / i", "float", "truediv[zero_division](read i, read i):f64"),
    ("d / 3.0", "float", "truediv(read d, 3.0:f64):f64"),
    ("d / d", "float", "truediv[zero_division](read d, read d):f64"),
    ("n / a", "float", "truediv[overflow, zero_division](convert int(read n), read a):f64"),
    ("a < b", "bool", "lt(read a, read b):bool"),
    ("a == 1", "bool", "eq(read a, 1:int):bool"),
    ("n < a", "bool", "lt(convert int(read n), read a):bool"),
    ("n < 3000000000", "bool", "lt(convert i64(read n), 3000000000:i64):bool"),
    ("n", "int", "convert int(read n)"),
    ("int(x)", "int", "convert int(read x)"),
    ("int(a)", "int", "read a"),
    ("int(5)", "int", "5:int"),
    ("int32(a)", "int32", "convert checked i32(read a)"),
    ("uint64(a + 1)", "uint64", "convert checked u64(add(read a, 1:int):int)"),
    ("-9223372036854775809", "int", "-9223372036854775809:int"),
    ("2147483647 + 1", "int", "2147483648:int"),
    # A constant is a float at once, too.
    ("d + 9007199254740993", "float", "add(read d, 9007199254740992.0:f64):f64"),
    ("float(9007199254740993)", "float", "9007199254740992.0:f64"),
    ("3000000000 / 2", "float", "1500000000.0:f64"),
    # An `int` may be too large for one.
    ("float(a)", "float", "convert checked f64(read a)"),
    ("float32(a)", "float32", "convert checked f32(read a)"),
    ("a * 0.5", "float", "mul(convert checked f64(read a), 0.5:f64):f64"),
    ("d / a", "float", "truediv[zero_division](read d, convert checked f64(read a)):f64"),
    ("a", "float", "convert checked f64(read a)"),
])
def test_numbers_without_a_limit(lowered: Lower, text: str, gives: str, thir: str) -> None:
    p = lowered(BIG.format(gives, text), real=True)
    fn = next(f for f in p.functions if f.id.name == "f")
    found = re.sub(r"#\d+ ", "", to_text(fn.statements[0], p, fn))
    assert found.removeprefix("return ").strip() == thir


@pytest.mark.parametrize("text, thir", [
    # Where nobody can tell when the right operand runs, nothing is kept.
    ("a + d * d", "add(convert checked f64(read a), mul(read d, read d):f64):f64"),
    ("d + say(d)", "add(read d, call say(read d)):f64"),
    ("a + say(d)", "block { _h0 = call say(read d) => "
                   "add(convert checked f64(read a), read _h0):f64 }"),
    # It fails as the left one does, if it fails.
    ("a + b * d", "add(convert checked f64(read a), "
                  "mul(convert checked f64(read b), read d):f64):f64"),
    ("a * float(b)", "mul(convert checked f64(read a), convert checked f64(read b)):f64"),
    # It may fail in another way, and that comes first.
    ("a + int32(b) * d", "block { _h0 = mul(convert f64(convert checked i32(read b)), "
                         "read d):f64 => add(convert checked f64(read a), read _h0):f64 }"),
    ("a - 1.0 / d", "block { _h0 = truediv[zero_division](1.0:f64, read d):f64 => "
                    "sub(convert checked f64(read a), read _h0):f64 }"),
    ("a / say(d)", "block { _h0 = call say(read d) => "
                   "truediv[zero_division](convert checked f64(read a), read _h0):f64 }"),
    # Written out it is the operand that converts.
    ("float(a) + say(d)", "add(convert checked f64(read a), call say(read d)):f64"),
    # What can change until then is read before, and what runs runs before.
    ("BIG + say(d)", "block { _h0 = read @BIG _h1 = call say(read d) => "
                     "add(convert checked f64(read _h0), read _h1):f64 }"),
    ("big() + say(d)", "block { _h0 = call big() _h1 = call say(read d) => "
                       "add(convert checked f64(read _h0), read _h1):f64 }"),
    # A constant cannot.
    ("LIMIT + say(d)", "block { _h0 = call say(read d) => "
                       "add(convert checked f64(read @LIMIT), read _h0):f64 }"),
    ("d * (a + say(d))", "mul(read d, block { _h0 = call say(read d) => "
                         "add(convert checked f64(read a), read _h0):f64 }):f64"),
])
def test_an_operator_converts_when_both_operands_are_there(lowered: Lower, text: str,
                                                           thir: str) -> None:
    p = lowered("from typing import Final\nBIG: int = 1\nLIMIT: Final[int] = 2\n"
                "def say(x: float) -> float:\n    print(1)\n    return x\n"
                "def big() -> int:\n    return BIG\n"
                f"def f(a: int, b: int, d: float) -> float:\n    return {text}\n", real=True)
    fn = next(f for f in p.functions if f.id.name == "f")
    found = re.sub(r"#\d+ ", "", to_text(fn.statements[0], p, fn))
    assert " ".join(found.split()).removeprefix("return ") == thir


def test_a_start_value_converts_where_it_stands(lowered: Lower) -> None:
    # It has no steps, and nobody sees in which order it fails.
    p = lowered("from typing import Final\nA: Final[int] = 1\nB: Final[float] = 2.0\n"
                "C: Final[float] = A + 1.0 / B\n", real=True)
    [c] = [g.value for g in p.globals if g.place.name == "C"]
    assert c is not None and to_text(c, p) == (
        "add(convert checked f64(read @A), truediv[zero_division](1.0:f64, read @B):f64):f64")


@pytest.mark.parametrize("text, gives, what", [
    (f"d * {10**400}", "float", "a whole number too large for a float"),
    ("int(d)", "int", "a conversion of a float to an int"),
    ("int(2.5)", "int", "a conversion of a float to an int"),
    ("int(n < 1)", "int", "a conversion of bool to int"),
    ("a < 2.5", "bool", "a comparison of int and float"),
    ("a << 2", "int", "the operator <<"),
    ("a >> n", "int", "the operator >>"),
    ("a ** 2", "int", "the operator **"),
    ("a & b", "int", "the operator &"),
    ("~a", "int", "the operator ~"),
    ("not a", "bool", "the truth of anything but a bool"),
])
def test_what_numbers_without_a_limit_cannot_do_yet(lowered: Lower, text: str, gives: str,
                                                    what: str) -> None:
    [found] = told(lowered, BIG.format(gives, text), real=True)
    assert found == f"__main__:4: {what}"


def test_a_variable_keeps_the_type_it_was_given(lowered: Lower) -> None:
    p = lowered("def f(n: int32) -> None:\n    a: int64 = n\n    a = n + 1\n    a += n\n")
    fn = next(f for f in p.functions if f.id.name == "f")
    text = re.sub(r"#\d+ ", "", to_text(fn, p))
    assert "a = convert i64(read n)" in text
    assert "a = convert i64(add[overflow](read n, 1:i32):i32)" in text
    assert "a = add[overflow](read a, convert i64(read n)):i64" in text


@pytest.mark.parametrize("takes, line", [
    ("uint8", "x += 1"), ("uint8", "x = x + 1"), ("uint8", "return x + 1"), ("int64", "f(n)"),
])
def test_a_number_is_only_converted_where_the_analysis_says_so(
        lowered: Lower, takes: str, line: str) -> None:
    def spoil(m: TpyModule) -> None:
        for s in next(f for f in m.functions if f.name == "f").body:
            if isinstance(s, TpyAugAssign):
                s.stored_value = None
            for name in ("init", "value"):
                if isinstance(getattr(s, name, None), TpyCoerce):
                    setattr(s, name, getattr(s, name).expr)
            if isinstance(s, TpyExprStmt) and isinstance(s.expr, TpyCall):
                s.expr.args[:] = [a.expr if isinstance(a, TpyCoerce) else a for a in s.expr.args]

    source = f"def f(x: {takes}, n: int32 = 1) -> {takes}:\n    {line}\n    return x\n"
    lowered(source)
    assert told(lowered, source, spoil=spoil) == [
        "__main__:4: internal: no conversion to the type that is due (from the analysis)"]


def test_the_bounds_of_a_loop_are_not_converted_either(lowered: Lower) -> None:
    def spoil(m: TpyModule) -> None:
        [loop] = [s for f in m.functions for s in f.body if isinstance(s, TpyForEach)]
        assert isinstance(loop.iterable, TpyCall)
        loop.iterable.args[:] = [a.expr if isinstance(a, TpyCoerce) else a
                                 for a in loop.iterable.args]
    for bounds in ("n, a", "a, n", "a, a, n"):
        source = (f"def f(a: int64, n: int32) -> None:\n    for i in range({bounds}):\n"
                  "        pass\n")
        lowered(source)
        assert told(lowered, source, spoil=spoil) == [
            "__main__:4: internal: no conversion to the type that is due (from the analysis)"]


@pytest.mark.parametrize("numbers, count", [
    ("a", "0:int, read a, 1:int"), ("n, a", "convert int(read n), read a, 1:int"),
    ("a, 10000000000, -2", "read a, 10000000000:int, -2:int"),
    # The analysis takes these as `int`, as no uint8 is -1.
    ("x, x, -1", "convert int(read x), convert int(read x), -1:int"),
])
def test_a_loop_over_numbers_without_a_limit(lowered: Lower, numbers: str, count: str) -> None:
    p = lowered(f"def f(a: int, n: int32, x: uint8) -> None:\n    for i in range({numbers}):\n"
                "        pass\n", real=True)
    fn = next(f for f in p.functions if f.id.name == "f")
    text = re.sub(r"#\d+ ", "", to_text(fn, p))
    assert "locals i: int" in text
    [loop] = [s for s in fn.statements if isinstance(s, ForEach)]
    assert isinstance(loop.source, Count)
    assert ", ".join(re.sub(r"#\d+ ", "", to_text(v, p, fn)) for v in (
        loop.source.start, loop.source.stop, loop.source.step)) == count


def test_a_comparison_takes_the_types_of_the_method(lowered: Lower,
                                                    monkeypatch: pytest.MonkeyPatch) -> None:
    source = "def f(a: int64, n: int32) -> bool:\n    return n < n\n"
    real = sema.compared
    monkeypatch.setattr(sema, "compared", lambda c, e: replace(real(c, e), left=INT64, right=INT64))
    p = lowered(source)
    text = to_text(next(f for f in p.functions if f.id.name == "f"), p)
    assert re.sub(r"#\d+ ", "", text).count("convert i64(read n)") == 2


def test_a_divisor_that_the_analysis_knows_is_not_checked(lowered: Lower) -> None:
    p = lowered("def f(a: int32, b: int32) -> int32:\n    if b != 0:\n        return a // b\n"
                "    return a // b\n")
    text = to_text(next(f for f in p.functions if f.id.name == "f"), p)
    assert "floordiv[overflow](" in text and "floordiv[overflow, zero_division](" in text


def test_only_a_class_of_numbers_converts(lowered: Lower) -> None:
    """A function may be called `__init__`, too."""
    p = lowered("def __init__(n: int32) -> int32:\n    return n\n__init__(1)\n")
    assert any(f.id.name == "__init__" for f in p.functions)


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


@pytest.mark.parametrize("t, default, thir", [
    ("int32", "int32(5)", "5:i32"), ("int64", "int64(5)", "5:i64"),
    ("int32", "-int32(5)", "-5:i32"),
    ("float", "3", "3.0:f64"), ("int32", "-LIMIT", "-4:i32"), ("str", "NAME", "read @NAME"),
    ("int32", "LIMIT", "read @LIMIT"), ("int64", "LIMIT", "convert i64(read @LIMIT)"),
    ("int", "LIMIT", "convert int(read @LIMIT)"), ("int8", "LIMIT", "4:i8"),
])
def test_a_default_that_is_a_constant(lowered: Lower, t: str, default: str, thir: str) -> None:
    p = lowered("from part import LIMIT, NAME\n"
                f"def f(n: {t} = {default}) -> None:\n    pass\nf()\n", real=True,
                part='from typing import Final\nLIMIT: Final = 4\nNAME: Final = "a"\n')
    [code] = [f for f in p.functions if f.id.name == "__init__" and f.id.module == "__main__"]
    assert f"call f({thir})" in re.sub(r"#\d+ ", "", to_text(code, p))
    [n] = next(f for f in p.functions if f.id.name == "f").params
    assert n.default is not None and to_text(n.default, p) == thir


def test_a_default_that_names_what_has_no_thir_is_refused_where_it_stands(lowered: Lower) -> None:
    source = "from part import LATE\ndef f(n: int = LATE) -> None:\n    pass\nf(1)\n"
    part = "from typing import Final\nK: Final[int] = 1\nLATE: Final[int] = K << 2\n"
    # Left out of the declaration, it would be missed only by who calls the function from C++.
    assert told(lowered, source, real=True, libs={"part": part}) == [
        "__main__:4: LATE (the operator <<)"]
    # A module of the user is refused itself.
    assert told(lowered, source, real=True, part=part) == ["part:5: the operator <<"]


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


MACROS = '''__tpy__ = {"mod": "macro"}
from tpyc.macro_api import ast, call_macro


@call_macro
def show(ctx, x):
    return ast.block(ast.quote("p(A)", names={"p": ctx.caller_ref("print"), "A": ctx.bind(x)}))


@call_macro
def clamp(ctx, x):
    v = ast.fresh_tmp("v")
    return ast.block(ast.quote("v = A\\nif v > 9:\\n    v = 9", names={"v": v, "A": ctx.bind(x)}),
                     ast.name(v))


@call_macro
def around(ctx, x):
    return ast.block(ast.quote("s(A)", names={"s": ctx.caller_ref("same"), "A": x.expr}),
                     ast.call(ctx.caller_ref("clamp"), [x.expr]))


@call_macro
def loop(ctx, n):
    return ast.block(ast.quote("for i in r(N):\\n    p(i)", names={
        "i": ast.fresh_tmp("i"), "r": ctx.builtin("range"), "p": ctx.caller_ref("print"),
        "N": ctx.bind(n)}))


@call_macro
def same(ctx, x):
    return ast.block([], ctx.bind(x))


@call_macro
def empty(ctx):
    return ast.block([])
'''
MACRO_NAMES = "from bm import around, clamp, empty, loop, same, show\n"


@pytest.mark.parametrize("source, gives, thir", [
    # A constant argument is no variable, so no name ends here.
    ("show(3)", "None", "expr call print(3:i32)"),
    ("show(n)", "None", "expr block { x = read n; => call print(read x) }"),
    ("return show(n)", "None", "expr block { x = read n; expr call print(read x); => None:unit } return"),
    ("loop(n)", "None",
     "expr block { n_ = read n foreach i count 0:i32 .. read n_ step 1:i32 "
     "{ expr call print(read i) } => None:unit }"),
    ("return loop(n)", "None",
     "expr block { n_ = read n foreach i count 0:i32 .. read n_ step 1:i32 "
     "{ expr call print(read i) } => None:unit } return"),
    ("same(n)", "None", "expr block { x = read n; => read x }"),
    ("empty()", "None", ""),
    ("return empty()", "None", "return"),
    ("return clamp(n)", "int32",
     "return block { x = read n v = read x if gt(read v, 9:i32):bool { v = 9:i32 } => read v }"),
    ("return around(n)", "int32",
     "return block { expr block { x = read n; => read x } => block { x_2 = read n "
     "v = read x_2 if gt(read v, 9:i32):bool { v = 9:i32 } => read v } }"),
])
def test_a_macro_that_gives_statements(lowered: Lower, source: str, gives: str,
                                       thir: str) -> None:
    p = lowered(f"{MACRO_NAMES}def f(n: int32) -> {gives}:\n    {source}\n", bm=MACROS)
    fn = next(f for f in p.functions if f.id.name == "f")
    assert set(fn.lines.values()) <= {5}
    found = " ".join(re.sub(r"#\d+ ", "", to_text(s, p, fn)) for s in fn.statements)
    # The names are `__tpy_m_x`; that of the parameter `n` clashes with none.
    found = found.replace("__tpy_m_n", "n_").replace("__tpy_m_", "")
    assert " ".join(found.split()) == thir


def test_the_block_of_a_macro_has_the_line_of_the_call(lowered: Lower) -> None:
    p = lowered(MACRO_NAMES + "def f(n: int32) -> None:\n    n += 1\n    loop(n)\n", bm=MACROS)
    fn = next(f for f in p.functions if f.id.name == "f")
    call = fn.statements[1]
    assert isinstance(call, ExprStmt) and isinstance(call.value, Block)
    assert [fn.lines[n.number or 0] for n in (call, call.value, call.value.value)] == [6, 6, 6]


def test_the_names_of_a_macro_are_never_of_the_module(lowered: Lower) -> None:
    p = lowered(MACRO_NAMES + "G = 1\nshow(G)\nif G < 2:\n    clamp(G)\n"
                "def f() -> int32:\n    return G\n", bm=MACROS)
    code = next(f for f in p.functions if f.id.name == "__init__")
    assert [g.place.name for g in p.globals] == ["G"]
    names = {v.name for v in code.locals}
    assert len(names) == 3 and all(n.startswith("__tpy_m_") for n in names)
    assert {n.place.name for n in walk(code.statements)
            if isinstance(n, Store) and isinstance(n.place, Local)} == names


def test_what_a_macro_builds_is_refused_at_the_call(lowered: Lower) -> None:
    macro = MACROS.replace("v = A\\n", "v = A if A > 1 else 2\\n")
    assert told(lowered, MACRO_NAMES + "def f(n: int32) -> int32:\n    return clamp(n)\n",
                bm=macro) == ["__main__:5: `a if c else b`"]


def test_what_the_program_reaches(lowered: Lower) -> None:
    """Of a library what it uses."""
    p = lowered("from part import used\ndef own() -> None:\n    pass\nprint(used(1))\n", libs={
        "part": "def used(n: int32) -> int32:\n    return inner(n)\n"
                "def inner(n: int32) -> int32:\n    return n\n"
                "def unused(x: list[int32]) -> None:\n    pass\n"
                "class Unused:\n    xs: list[int32]\n"})
    names = [(f.id.module, f.id.name, f.id.overload) for f in p.functions]
    assert names[0] == ("__main__", "__init__", 0)
    assert sorted(names[1:]) == [("__main__", "own", 0), ("part", "inner", 0), ("part", "used", 0),
                                 ("testlib", "print", 0)]
    assert [m.name for m in p.modules if m.code is not None] == ["__main__"]


WHOLE = ("from typing import ClassVar, Final\nZERO: Final[int] = 0\nQ: Final[int] = 5 // ZERO\n"
         "def unused(n: int32) -> int32:\n    return inner(n)\n"
         "def inner(n: int32) -> int32:\n    return n\n"
         "class Unused:\n    K: Final[int32] = 2\n    made: ClassVar[int32] = K\n"
         "    def __init__(self) -> None:\n        pass\n    def f(self) -> None:\n        pass\n"
         "class Plain:\n    n: int32\n")


@pytest.mark.parametrize("use", ["import part\n", "from part import inner\ninner(1)\n",
                                 "import between\n"])
def test_a_module_of_the_user_is_there_whole(lowered: Lower, use: str) -> None:
    """Whatever the program uses of it; `Q` fails before any code runs, as at CPython's import."""
    p = lowered(use, part=WHOLE, between="import part\n")
    assert {(f.id.owner, f.id.name) for f in p.functions if f.id.module == "part"} == {
        (None, "unused"), (None, "inner"), ("Unused", "__init__"), ("Unused", "f"),
        ("Plain", "__init__")}
    assert {c.id.name for c in p.classes if c.id.module == "part"} == {"Unused", "Plain"}
    assert {(g.place.owner, g.place.name) for g in p.globals} == {
        (None, "ZERO"), (None, "Q"), ("Unused", "K"), ("Unused", "made")}
    # Of a library nothing is there that is not used.
    p = lowered(use, libs={"part": WHOLE, "between": "import part\n"})
    assert {f.id.name for f in p.functions if f.id.module == "part"} == (
        {"inner"} if "inner" in use else set())
    assert [c for c in p.classes if c.id.module == "part"] == []
    assert set(constants(p)) == ({"ZERO", "Q"} if "inner" in use else set())


NEED = ("ZERO: Final[int] = 0\nclass Need:\n    n: int32\n"
        "    def __init__(self, n: int32) -> None:\n        self.n = n\nclass Wrap:\n    need: Need\n    BAD: Final[float] = 1 / ZERO\n")


@pytest.mark.parametrize("source, errors", [
    ("K: Final[tuple[int32, bool]] = (1, True)\n", ["5: a tuple", "5: Final"]),
    ("K: Final[char] = char('a')\n", ["5: the type char", "5: Final"]),
    ("N: Final[int] = 1\nK: Final[int] = N << 2\n", ["6: the operator <<"]),
    ("class T(Protocol):\n    def f(self) -> int32: ...\n", ["5: a protocol"]),
    ("class E(Enum):\n    A = 1\n", ["5: an enum"]),
    ("class G[T]:\n    def f(self) -> int32:\n        return 1\n", ["5: a generic class"]),
    ("def g[T](x: T) -> T:\n    return x\n", ["5: a generic function"]),
    ("class A:\n    n: int32\nclass B(A):\n    m: int32\n", ["7: a class with a base class"]),
    ("type N = int32\n", ["5: a type alias"]),
    ("def f(xs: list[int32]) -> None:\n    pass\n", ["5: the type list[int32]"]),
    ("class L:\n    xs: list[int32]\n    def __init__(self) -> None:\n        self.xs = []\n",
     ["6: a field of the type list[int32]"]),
    ("K: Final[int32] = 1\ndef K() -> int32:\n    return 2\n",
     ["6: K, a function and a variable,"]),
    ("class K:\n    n: int32\nK: Final[int32] = 1\n", ["7: K, a class and a variable,"]),
    ("from other import K\nK: Final[int32] = 1\n", ["6: a write of K, an imported variable,"]),
    (NEED, []),
], ids=["tuple", "char", "shift", "protocol", "enum", "generic_class", "generic_function", "base",
        "alias", "list_parameter", "list_field", "function_twice", "class_twice", "import_twice",
        "needs"])
def test_a_module_of_the_user_is_asked_what_the_main_one_is(lowered: Lower, source: str,
                                                            errors: list[str]) -> None:
    """Also where nothing of it is used."""
    source = "from typing import Final, Protocol\nfrom enum import Enum\n" + source
    other = "from typing import Final\nK: Final[int32] = 3\n"
    for name, main, more in (("__main__", source, {}), ("part", "import part\n", {"part": source})):
        if errors:
            assert told(lowered, main, real=True, other=other, **more) == [
                f"{name}:{e}" for e in errors]
        else:
            p = lowered(main, real=True, other=other, **more)
            assert {c.id.name for c in p.classes if c.id.module == name} == {"Need", "Wrap"}
            assert Global(name, "Wrap", "BAD") in {g.place for g in p.globals}


@pytest.mark.parametrize("source, main, part", [
    # Other modules cannot have variables yet, as nothing runs the code that sets them.
    ("x = 1\n", [], ["part:3: x, a variable of an imported module,"]),
    ("print(1)\n", [], []),
    ("x = [1]\n", ["3: the type list[int32]", "3: a list"],
     ["part:3: the type list[int32]", "part:3: a list"]),
], ids=["variable", "call", "list"])
def test_what_a_module_runs_is_refused_at_its_import_too(lowered: Lower, source: str,
                                                         main: list[str], part: list[str]) -> None:
    if main:
        assert told(lowered, source, real=True) == [f"__main__:{e}" for e in main]
    else:
        lowered(source, real=True)
    assert told(lowered, "import part\n", real=True, part=source) == [
        "__main__:3: an import of part, a module with code of its own,", *part]


@pytest.mark.parametrize("way", [
    "from part import *\n", "from between import *\n", "from part import N\n",
    "from between import N\n", "from part import M as N\n"],
    ids=["star", "star_of_star", "named", "named_of_star", "as"])
@pytest.mark.parametrize("write, line", [
    ("N = 25\n", 4), ("N: int32 = 25\n", 4), ("N: Final[int32] = 25\n", 4), ("N += 1\n", 4),
    ("for N in range(3):\n    pass\n", 4), ("if f() > 0:\n    N = 25\n", 5),
    ("def g() -> None:\n    global N\n    N = 25\ng()\n", 6),
    ("def g() -> None:\n    global N\n    N += 1\ng()\n", 6),
    ("def g() -> None:\n    global N\n    for N in range(3):\n        pass\ng()\n", 6),
], ids=["assigned", "annotated", "final", "augmented", "loop", "branch", "global", "global_augmented",
        "global_loop"])
def test_a_write_of_an_imported_variable_is_refused(lowered: Lower, way: str, write: str,
                                                    line: int) -> None:
    """Python reads the other module's until the write runs, and then the module's own. In the main
    module and in another."""
    part = "from typing import Final\nN: Final[int32] = 9\nM: Final[int32] = 8\n"
    reads = "def f() -> int32:\n    return N\n"
    source = "from typing import Final\n" + way + write.replace("f()", "N") + reads + "f()\n"
    more = {"part": part, "between": "from part import *\n"}
    line += 1
    assert told(lowered, source, **more) == [
        f"__main__:{line}: a write of N, an imported variable,"]
    assert f"user:{line}: a write of N, an imported variable," in told(
        lowered, "import user\n", user=source, **more)


@pytest.mark.parametrize("way", ["from part import *\n", "from part import N\n"])
def test_a_local_may_have_the_name_of_an_imported_variable(lowered: Lower, way: str) -> None:
    p = lowered(way + "def f(k: int32) -> int32:\n    N = k\n    N += 1\n    return N\n"
                "def g(N: int32) -> int32:\n    N += 1\n    return N\n"
                "def h() -> int32:\n    n = 0\n    for N in range(3):\n        n += N\n"
                "    return n\ndef r() -> int32:\n    return N\nf(1)\ng(1)\nh()\nr()\n",
                part="from typing import Final\nN: Final[int32] = 9\n")
    reads = {f.id.name for f in p.functions for n in walk(f.statements)
             if n == Global("part", None, "N")}
    assert reads == {"r"}


def test_what_nobody_uses_is_refused_where_it_stands(lowered: Lower) -> None:
    part = ("from typing import Final\ndef one() -> int32:\n    return 1\n"
            "def unused(xs: list[int32]) -> int32:\n    return xs[0]\n"
            "class Unused:\n    xs: list[int32]\n    def __init__(self) -> None:\n"
            "        self.xs = []\nK: Final[int] = 1\nLATE: Final[int] = K << 2\n")
    source = "from part import one, LATE\nprint(one())\nprint(LATE)\n"
    # Once each, and not again where it is used.
    assert told(lowered, source, real=True, part=part) == [
        "part:6: the type list[int32]", "part:9: a field of the type list[int32]",
        "part:13: the operator <<"]
    assert told(lowered, source, real=True, libs={"part": part}) == [
        "__main__:5: LATE (the operator <<)"]


@pytest.mark.parametrize("real", [False, True], ids=["minimal", "real"])
def test_what_an_output_writes_types_with_is_in_every_program(lowered: Lower, real: bool) -> None:
    """The program names none of them, and an output may need any."""
    p = lowered("print(1)\n", real)
    sizes = (8, 16, 32, 64) if real else (8, 32, 64)
    assert {b.type for b in p.builtins} == {
        *(FixedInt(n, s) for n in sizes for s in (True, False) if real or (n, s) != (32, False)),
        Float(), Float(32), Bool(), BigInt(), Str(), Bytes(), *([Char()] if real else [])}
    views = index_of(p).views
    assert views.keys() == {Str(), Bytes()}
    assert all(b.bindings["cpp"].text for b in p.builtins)
    assert all(c.native is not None and c.native.bindings["cpp"].text for c in views.values())


def _changed(tmp_path: Path, pattern: str, new: str) -> Path:
    """A copy of the minimal library with another text in `tpy/_core/_types.py`."""
    shutil.copytree(LIB, tmp_path / "lib")
    file = tmp_path / "lib" / "tpy" / "_core" / "_types.py"
    text, n = re.subn(pattern, new, file.read_text(), flags=re.S)
    assert n == 1
    file.write_text(text)
    return tmp_path / "lib"


def test_a_built_in_type_without_methods_is_one(lowered: Lower, tmp_path: Path) -> None:
    library = _changed(tmp_path, r"class int64\(.*?(?=\n@builtin_type)", "class int64: ...\n")
    p = lowered("def f(n: int32) -> float:\n    return n / 2\n", library=library)
    [int64] = [b for b in p.builtins if b.type == FixedInt(64)]
    assert int64.id == ClassId("tpy", "int64") and "cpp" in int64.bindings


def test_a_view_without_methods_is_one(lowered: Lower, tmp_path: Path) -> None:
    library = _changed(tmp_path, r"class StrView\(.*?(?=\n@builtin_type|\Z)", "class StrView: ...\n")
    p = lowered("def f(s: str) -> None:\n    print(s)\n", library=library)
    assert index_of(p).views[Str()].id == ClassId("tpy", "StrView")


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


def constants(p: Program) -> dict[str, str]:
    return {g.place.name: to_text(g.value, p) for g in p.globals
            if g.place.owner is None and g.value is not None}


def test_constants_are_no_statements(lowered: Lower) -> None:
    p = lowered("from typing import Final\nN: Final[int32] = 3\nM: Final[int64] = N\n"
                "S: Final = \"a\"\nV: Final[StrView] = S\nF: Final[float] = N * 2\n"
                "B: Final[bool] = N < 9\nX = N\n", real=True)
    assert constants(p) == {
        "N": "3:i32", "M": "convert i64(read @N)", "S": '"a":str', "V": "read @S",
        "F": "convert f64(mul[overflow](read @N, 2:i32):i32)", "B": "lt(read @N, 9:i32):bool"}
    assert all(g.final for g in p.globals if g.value is not None)
    [code] = [f for f in p.functions if f.id.name == "__init__" and f.id.module == "__main__"]
    assert re.sub(r"#\d+ ", "", to_text(code.statements[0], p, code)).strip() \
        == "@X = read @N"
    assert len(code.statements) == 1


PART = "from typing import Final\nN: Final[int32] = 3\nM: Final[int32] = N\n"


@pytest.mark.parametrize("head, name", [
    ("from part import N\n", "N"), ("from part import N as K\n", "K"),
    ("import part\n", "part.N"), ("import part as q\n", "q.N"),
    # Passed on by another module, under another name too.
    ("from between import N\n", "N"), ("from between import A\n", "A"),
    ("import between\n", "between.A"),
])
def test_a_constant_of_another_module(lowered: Lower, head: str, name: str) -> None:
    p = lowered(f"{head}def f() -> int32:\n    return {name}\nprint(f())\n", part=PART,
                between="from part import N\nfrom part import N as A\n")
    fn = next(f for f in p.functions if f.id.name == "f")
    [read] = [n for n in walk(fn.statements) if isinstance(n, Global)]
    assert read == Global("part", None, "N")
    # The others of its module, too: one that nobody reads may fail before any code runs.
    assert set(constants(p)) == {"N", "M"}


@pytest.mark.parametrize("body", ["return N", "N = 5\n    return N"])
def test_a_name_of_the_function_is_no_constant(lowered: Lower, body: str) -> None:
    p = lowered(f"from part import N\ndef f({'N: int32' if body == 'return N' else ''}) -> int32:"
                f"\n    {body}\nprint(f({1 if body == 'return N' else ''}))\n", part=PART)
    assert "@" not in to_text(next(f for f in p.functions if f.id.name == "f"), p)


def test_one_that_nobody_reads_is_in_the_program_of_a_library_module_that_is(lowered: Lower) -> None:
    def program(read: str) -> Program:
        return lowered(f"from part import g, LATE\nprint({read})\n", libs={"part": (
            "from typing import Final\nZERO: Final[int] = 0\nQ: Final[int] = 5 // ZERO\n"
            "LATE: Final[int] = ZERO << 2\nON: Final[int] = LATE\n"
            "def g() -> int32:\n    return 1\n")}, real=True)
    assert set(constants(program("g()"))) == {"ZERO", "Q"}
    with pytest.raises(Refused) as refused:
        program("LATE")
    [(module, why)] = refused.value.problems
    assert (module, why.line) == ("__main__", 4)
    assert str(why) == "LATE (the operator <<) is not supported yet"


def test_a_constant_of_a_type_without_thir_is_refused_where_it_stands(lowered: Lower) -> None:
    source = ("from typing import Final\nPAIR: Final[tuple[int32, bool]] = (1, True)\n"
              "def f() -> int32:\n    return PAIR[0]\n")
    assert told(lowered, source, real=True) == [
        "__main__:4: a tuple", "__main__:4: Final", "__main__:6: the variable PAIR"]


@pytest.mark.parametrize("name", ["part.plain", "sys.maxsize"])
def test_another_variable_of_a_module_is_refused_as_such(lowered: Lower, name: str) -> None:
    with pytest.raises(Refused) as refused:
        lowered(f"import {name.split('.')[0]}\nprint({name})\n", real=True,
                part=PART + "plain = 1\n")
    assert all(isinstance(why, NotSupported) for _, why in refused.value.problems)


def test_a_constant_is_the_same_in_each_part_of_a_chain(lowered: Lower) -> None:
    p = lowered("from part import N\ndef f(n: int32) -> bool:\n    return 0 < N < n\n"
                "print(f(1))\n", part=PART)
    assert next(f for f in p.functions if f.id.name == "f").locals == ()


F = "def f(n: int32, b: bool) -> None:\n    "


@pytest.mark.parametrize("source, what", [
    (F + "for i in [1, 2]:\n        pass\n", "a `for` loop over anything but `range(..)`"),
    (F + "for c in 'ab':\n        pass\n", "a `for` loop over anything but `range(..)`"),
    (F + "for k, i in enumerate(range(n)):\n        pass\n",
     "a `for` loop over anything but `range(..)`"),
    (F + "for i in range(n):\n        pass\n    else:\n        n = 1\n", "a `for` with `else`"),
    (F + "x = range(3)\n", "the type Range[int32]"),
    (F + "while b:\n        pass\n    else:\n        n = 1\n", "a `while` with `else`"),
    (F + "x = 1 if b else 2\n", "`a if c else b`"),
    (F + "n ** 2\n", "the operator **"),
    (F + "n & 2\n", "the operator &"),
    (F + "n &= 2\n", "the operator &"),
    (F + "~n\n", "the operator ~"),
    (F + "if n:\n        pass\n", "the truth of anything but a bool"),
    (F + "x = not n\n", "the truth of anything but a bool"),
    (F + "x = b and not n\n", "the truth of anything but a bool"),
    (F + "x = n and 1\n", "the truth of anything but a bool"),
    (F + "x: int32 | None = None\n", "an Optional"),
    (F + "x = [1]\n", "the type Array[int32, 1]"),
    (F + "x = (1, 2)\n", "a tuple"),
    (F + "assert b\n", "an `assert`"),
    (F + "raise ValueError()\n", "a `raise`"),
    ("def f[T](x: T) -> T:\n    return x\n", "a generic function"),
    ("def f(x: list[int32]) -> None:\n    pass\n", "the type list[int32]"),
    ("type A = int32\n", "a type alias"),
    ("from typing import Iterator\ndef f() -> Iterator[int32]:\n    yield 1\n", "a generator"),
    ("async def f() -> None:\n    pass\n", "an async function"),
    (F + "x, n = n, 1\n", "unpacking"),
    (F + "def g() -> None:\n        pass\n", "a `def` inside another statement"),
    (F + "del n\n", "a `del`"),
    (F + "while (x := 1) < n:\n        pass\n", "`:=`"),
    (F + "x = print(1)\n", "a variable without a value (None)"),
    ("X: None = None\n", "a variable without a value (None)"),
    # The first of the two has no place of its own: it stands where the value does.
    ("a = b = [1]\n", "the type list[int32]"),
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
        lowered(F + "n & 2\n    n | 2\n\ndef g() -> None:\n    x = [1]\n", real=True)
    assert {e.line for _, e in refused.value.problems} == {4, 5, 8}


def test_what_a_condition_has_says_nothing_about_its_statements(lowered: Lower) -> None:
    with pytest.raises(Refused) as refused:
        lowered(F + "if n:\n        n | 2\n    else:\n        n ^ 2\n"
                    "    while n:\n        n & 2\n"
                    "    for i in range(n | 2, n ^ 2, n & 2):\n        n | 2\n", real=True)
    assert [(e.line, str(e).split()[2]) for _, e in refused.value.problems] == [
        (4, "of"), (5, "|"), (7, "^"), (8, "of"), (9, "&"),
        (10, "|"), (10, "^"), (10, "&"), (11, "|")]


def body_of(lowered: Lower, source: str, name: str = "f") -> str:
    p = lowered(source)
    fn = next(f for f in p.functions if f.id.name == name)
    text = re.sub(r"#\d+ ", "", to_text(fn, p))
    return re.sub(r"  lines [^\n]*\n", "", text)


def test_texts(lowered: Lower) -> None:
    assert body_of(lowered, """\
def g(a: str, b: bytes = b'x', c: str = "y") -> str:
    return a
def f(s: str, b: bytes) -> bool:
    x = "a\\0b"
    y = s + x
    x += g(y)
    b = b + b'\\xff'
    n = len(s) + len(b)
    return x < s
""") == """\
fn f(s: str, b: bytes) -> bool
  locals x: str, y: str, n: i32
  x = "a\\x00b":str
  y = call str.__add__(read s, read x)
  x = call str.__add__(read x, call g(read y, b'x':bytes, "y":str))
  b = call bytes.__add__(read b, b'\\xff':bytes)
  n = add[overflow](call len[str](read s), call len[bytes](read b)):i32
  return call str.__lt__(read x, read s)
"""


def test_a_local_that_the_analysis_holds_as_a_view_is_a_text(lowered: Lower) -> None:
    assert body_of(lowered, """\
def f(s: str, b: bytes) -> bool:
    x = "a"
    y = b
    if x < s != x or s == x:
        x = x
        return x == "b"
    return b >= y
""") == """\
fn f(s: str, b: bytes) -> bool
  locals x: str, y: bytes
  x = "a":str
  y = read b
  if or(and(call str.__lt__(read x, read s), call str.__ne__(read s, read x)), \
call str.__eq__(read s, read x))
    x = read x
    return call str.__eq__(read x, "b":str)
  return call bytes.__ge__(read b, read y)
"""


@pytest.mark.parametrize("t", ["str", "bytes"])
def test_a_view_that_the_analysis_settled_on_is_no_type(lowered: Lower, t: str) -> None:
    # In one arm it is given another such local, in the other the parameter itself.
    assert f"  locals v: {t}, w: {t}\n" in body_of(lowered, f"""\
def f(p: {t}, n: int32) -> {t}:
    v = p
    if n == 0:
        return p
    elif n == 1:
        w = v
    else:
        w = p
    return w
""")


TEXT = "def f(s: str, b: bytes, n: int32) -> None:\n    "


@pytest.mark.parametrize("source, what", [
    (TEXT + "s.upper()\n", "a method call"),
    (TEXT + "s[0]\n", "an element"),
    (TEXT + "b[1:]\n", "an element"),
    (TEXT + "for c in b:\n        pass\n", "a `for` loop over anything but `range(..)`"),
    (TEXT + "if s:\n        pass\n", "the truth of anything but a bool"),
    (TEXT + "while b:\n        pass\n", "the truth of anything but a bool"),
    (TEXT + "x = s and 'a'\n", "the truth of anything but a bool"),
    (TEXT + "x = str(n)\n", "a conversion of int32 to str"),
    (TEXT + "x = bytes(b)\n", "a conversion of bytes to bytes"),
    (TEXT + "x = f'{n}'\n", "an f-string"),
    (TEXT + "x = s * 2\n", "the operator * on anything but numbers"),
    (TEXT + "x = 2 * b\n", "the operator * on anything but numbers"),
    (TEXT + "x = 'a' in s\n", "the operator in"),
    (TEXT + "x = b'a' not in b\n", "the operator not in"),
    (TEXT + "x = bool(s)\n", "the truth of anything but a bool"),
    (TEXT + "x = s; y = bool(x)\n", "the truth of anything but a bool"),
    (TEXT + "x = s == 1\n", "a comparison of str and int32"),
    (TEXT + "x = s != b\n", "a comparison of str and bytes"),
    # Also where the analysis holds one as a view.
    (TEXT + "x = s; y = b == x\n", "a comparison of bytes and str"),
    (TEXT + "x = String('a')\n", "the type String"),
    (TEXT + "x = s + String('a')\n", "the type String"),
    (TEXT + "x: StrView = s\n", "the type StrView"),
    (TEXT + "x: BytesView = b\n", "the type BytesView"),
    (TEXT + "x: StrView\n", "the type StrView"),
    (TEXT + "x: char = 'a'\n", "the type char"),
    (TEXT + "x = bytearray(b)\n", "the type bytearray"),
    ("def f(s: String) -> None:\n    pass\n", "the type String"),
    ("def f(s: StrView) -> None:\n    pass\n", "the type StrView"),
    ("def f(s: char) -> None:\n    pass\n", "the type char"),
    ("def f(s: bytearray) -> None:\n    pass\n", "the type bytearray"),
    ("def f(b: BytesView) -> None:\n    pass\n", "the type BytesView"),
    ("def f(b: Own[bytes]) -> None:\n    pass\n", "the type Own[bytes]"),
    ("def f(s: Own[str]) -> None:\n    pass\n", "the type Own[str]"),
    ("def f(s: bytes) -> Own[bytes]:\n    return s\n", "the type Own[bytes]"),
])
def test_what_a_text_cannot_do_yet_is_refused_at_its_line(lowered: Lower, source: str,
                                                          what: str) -> None:
    with pytest.raises(Refused) as refused:
        lowered("from tpy import *\n" + source, real=True)
    first = refused.value.problems[0][1]
    assert (first.line, str(first)) == (5 if source.startswith(TEXT) else 4,
                                        f"{what} is not supported yet")


def test_a_native_function_with_another_cpp_result_is_refused(lowered: Lower) -> None:
    source = """\
from tpy import *
from tpy.extern import native
@native("count", cpp_return_type=RESULT)
def count() -> int32: ...
def f() -> None:
    x = count()
"""
    lowered(source.replace("RESULT", "int32"), real=True)
    lowered(source.replace("RESULT", "I").replace(
        "import *", "import *\nfrom tpy import int32 as I", 1), real=True)
    with pytest.raises(Refused) as refused:
        lowered(source.replace("RESULT", "uint64"), real=True)
    assert str(refused.value.problems[0][1]) == (
        "a native function whose C++ result has a type of its own is not supported yet")


def test_a_refused_argument_of_print_is_not_named(lowered: Lower) -> None:
    with pytest.raises(Refused) as refused:
        lowered("import builtins\n"
                "def f(n: int32, s: str) -> None:\n    builtins.print(n, s[0], s[0:1])\n",
                real=True)
    assert "this argument is not supported yet" in [str(why) for _, why in refused.value.problems]


def test_a_view_that_a_native_function_declares_is_refused(lowered: Lower) -> None:
    with pytest.raises(Refused) as refused:
        lowered("""\
from tpy import *
from tpy.extern import native
@native(cpp_template="std::string_view({0}).substr(0, 1)")
def cut(s: str) -> StrView: ...
def f(s: str) -> None:
    x = cut(s)
""", real=True)
    first = refused.value.problems[0][1]
    # Where the local `x` is declared.
    assert (first.line, str(first)) == (6, "the type StrView is not supported yet")


@pytest.mark.parametrize("source, what", [
    ("b += s", "'+': bytes and str"), ("b += n", "'+': bytes and int32"),
    ("b -= b'a'", "'-': bytes and bytes"), ("s -= 'a'", "'-': str and str"),
    ("s /= 'a'", "'/': str and str"), ("s *= 'a'", "'*': str and str"),
    ("G -= 'a'", "'-': str and str"), ("H += s", "'+': bytes and str"),
    # Also where the analysis holds the variable as a view.
    ("x = s; x -= 'a'", "'-': str and str"), ("x = b; x += s", "'+': bytes and str"),
])
def test_operands_that_the_analysis_let_pass(lowered: Lower, source: str, what: str) -> None:
    """The error that it gives for the form with two operands."""
    head = "G = 'a'\nH = b'a'\n" + TEXT.replace("    ", "    global G, H\n    ")
    with pytest.raises(Refused) as refused:
        lowered(head + source + "\n")
    [(_, problem)] = refused.value.problems
    assert isinstance(problem, Invalid)
    assert (problem.line, str(problem)) == (7, f"Invalid operand types for {what}")


def test_a_type_without_a_declaration_is_named(lowered: Lower) -> None:
    with pytest.raises(Refused) as refused:
        lowered("from tpy import int16\ndef f() -> None:\n    x: int16 = 3\n")
    [(_, problem)] = refused.value.problems
    assert isinstance(problem, MissingFact)
    assert problem.line == 5 and "tpy.int16" in problem.fact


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


def test_a_new_object_of_another_class_is_refused(lowered: Lower) -> None:
    def problems(source: str, **how: bool) -> list[str]:
        with pytest.raises(Refused) as refused:
            lowered(source, **how)
        return [f"{e.line}: {e}" for _, e in refused.value.problems]

    assert problems("class A[T]:\n    pass\nA[int32]()\n") == [
        "3: a generic class is not supported yet",
        "5: a call with type arguments is not supported yet"]
    assert problems("def f() -> None:\n    bytearray(b'a')\n", real=True) == [
        "4: the type bytearray is not supported yet"]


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
    f = "def f(n: int32) -> int32:\n    return n & 2\n"
    assert told(lowered, "from part import f as g\ng(1)\n" + f, part="\n\n" + f, real=True) == [
        "__main__:6: the operator &", "part:6: the operator &"]


def test_a_variable_that_a_refused_statement_binds(lowered: Lower) -> None:
    """It is one of the program's own module, not an imported one."""
    loop = "__main__:3: a `for` loop over anything but `range(..)`"
    assert told(lowered, "for i in [1, 2]:\n    pass\nj = i\n", real=True) == [
        loop, "__main__:5: the variable i"]
    # Its body is read all the same, and what is bound there is known.
    assert told(lowered, "for i in [1, 2]:\n    j = 1\nprint(j)\n", real=True) == [loop]


def test_a_store_of_a_variable_without_a_type_is_an_error(lowered: Lower) -> None:
    f = "def f() -> None:\n    global X\n    X = g(1)\n"
    g = "def g(n: int32) -> int32:\n    return n\n"
    assert told(lowered, "from part import f\nf()\n", part="X: int32\n" + g + f) == [
        "part:8: X, a variable of an imported module,"]
    # In the program's own module it has one.
    lowered("X: int32\n" + g + f + "f()\n")
    # What is told of the variable is not told of each store again; of the value it is.
    assert told(lowered, "from tpy import int16\nX: int16 = 1\n"
                "def f() -> None:\n    global X\n    X = 2\n") == [
        f"__main__:{line}: internal: no declaration of tpy.int16 (from the library)"
        for line in (4, 7)]
    for store, lines in (("X = 'b'", (4,)), ("X += 'b'", (4, 7))):
        t = "char" if len(lines) == 1 else "String"
        assert told(lowered, f"from tpy import {t}\nX: {t} = {t}('a')\n"
                    f"def f() -> None:\n    global X\n    {store}\n", real=True) == [
            f"__main__:{line}: the type {t}" for line in lines]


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


@pytest.mark.parametrize("before, after", [("", "m"), ("i: int64 = 0\n    ", "7")])
def test_a_loop_counts_in_the_type_of_its_numbers(lowered: Lower, before: str, after: str) -> None:
    """Not in that of its variable, which can be wider."""
    text = loops(lowered, f"m: int64 = 5\n    {before}for i in range(n):\n        i = {after}\n")
    assert "locals m: i64, i: i64, _h0: i32\n" in text
    assert "foreach _h0 count 0:i32 .. read n step 1:i32\n    i = convert i64(read _h0)\n" in text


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
