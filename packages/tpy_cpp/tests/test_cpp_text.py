"""The C++ of small programs, whose answers from the analysis are written by hand."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from typing import Any

import pytest

from thir_samples import (
    BOOL, BUILTINS, I32, STR, UNIT, VIEWS, call, cpp_type, func, is_kept, named, named_views, num,
    op, read, reads_given,
)
from tpy_cpp import Home, NotPrinted, Source, Sources, print_program
from tpy_mir import (
    BodyId, Counter, Gaps, Keep, MirResult, MissingAnswer, Saves, Slot, Storage, Table,
)
from tpy_thir import (
    BigInt, Binding, BindingKind, Block, Break, BuiltinDecl, Char, ClassDecl, ClassId, Continue,
    Convert, Count, Effects, ExprStmt, FixedInt, Float, ForEach, FuncId, FunctionDecl,
    Global, GlobalDecl, If, Literal, Local, LocalDecl, Logic, LogicOp, Module, NativeFunction,
    ParamDecl, Program, Read, Return, Stmt, Store, Type, TypeParam, TypeVar, Value, While,
    check, number, walk,
)

HOMES = {"main": Home("app::prog", "prog.hpp"), "other": Home("app::other", "other.hpp"),
         "headers": Home("app::headers", "headers.hpp", has_headers=True)}
G = Global("main", None, "G")


def native(name: str, cpp: str, *params: str) -> FunctionDecl:
    return FunctionDecl(FuncId("lib", None, name), tuple(ParamDecl(p, I32) for p in params), I32,
                        NativeFunction(Effects(), {"cpp": Binding(BindingKind.TEMPLATE, cpp)}),
                        may_interrupt=False)


TWICE = native("twice", "({0} + {0})", "a")
SWAP = native("swap", "sub({1}, {0})", "a", "b")
OUT = FunctionDecl(FuncId("lib", None, "out"), (ParamDecl("a", I32),), UNIT, NativeFunction(
    Effects(), {"cpp": Binding(BindingKind.TEMPLATE, "cout << {0}")}), may_interrupt=False)
MORE = native("more", "f({0}, {1})", "a")
TYPED = native("typed", "static_cast<{cpp}>({0})", "a")
DIGIT = native("digit", "f({\u0660})", "a")
PAIR = native("pair", "g({0}), {1}", "a", "b")
PLUS = native("plus", "{0} + 1", "a")
LENDS = FunctionDecl(FuncId("lib", None, "lends"), (), Char(), NativeFunction(
    Effects(), {"cpp": Binding(BindingKind.TEMPLATE, "text()")}), may_interrupt=False)
BOUND = FunctionDecl(FuncId("lib", None, "bound"), (ParamDecl("a", I32),), I32, NativeFunction(
    Effects(), {"cpp": Binding(BindingKind.FUNCTION, "bound")}), may_interrupt=False)
UNBOUND = FunctionDecl(FuncId("lib", None, "unbound"), (ParamDecl("a", I32),), I32,
                       NativeFunction(Effects()), may_interrupt=False)
FOREIGN = FunctionDecl(FuncId("headers", None, "foreign"), (ParamDecl("a", I32),), I32,
                       NativeFunction(Effects(), {"cpp": Binding(BindingKind.TEMPLATE, "x({0})")}),
                       may_interrupt=False)
VOID = number(FunctionDecl(FuncId("other", None, "nothing"), (), UNIT, (), may_interrupt=False))
BRACED = native("braced", "f({{1}}, {0})", "a")
OTHER = FunctionDecl(FuncId("other", None, "new"), (ParamDecl("n", I32),), I32,
                     (Return(read("n")),), may_interrupt=False)


def add(a: Value, b: Value) -> Value:
    return op("add", a, b, checks=("overflow",))


def less(a: Value, b: Value) -> Value:
    return op("lt", a, b, type=BOOL)


NEW = call(OTHER.id, num(1), gives=I32)


def result(fn: Any, saved: tuple[int, ...] = (), unit: int | None = None,
           slots: Mapping[str, Slot] | None = None) -> MirResult:
    """Every unit has its answer: `saved` belongs to the one of `unit`, else to the
    first statement. No store takes a variable over."""
    r = MirResult(Table("slots", slots or {}), moves=Table("moves", {
        n: False for _, n in reads_given(fn)}))
    units = [n.number for n in walk(fn.statements) if isinstance(n, Stmt)]
    units += [n.cond.number for n in walk(fn.statements) if isinstance(n, (If, While))]
    units += [n.b.number for n in walk(fn.statements) if isinstance(n, Logic)]
    units += [n.value.number for n in walk(fn.statements) if isinstance(n, Block)]
    units += [v.number for n in walk(fn.statements) if isinstance(n, ForEach)
              for v in (n.source.start, n.source.stop, n.source.step)]
    unit = fn.statements[0].number if unit is None and fn.statements else unit
    for k in units:
        assert k is not None
        r.saves.put(k, Saves(tuple((n, Keep.VALUE) for n in saved if k == unit)))
    return r


def stands(at: Any, position: int = 0) -> Slot:
    """Of a variable that is declared at a statement or value, without a value."""
    return Slot(BodyId(), position, at.number)


def starts(at: Any, position: int = 0) -> Slot:
    """Of one that is declared with its first value."""
    return replace(stands(at, position), starts=True)


def v_of(fn: FunctionDecl) -> Any:
    """What the first statement returns."""
    first = fn.statements[0]
    assert isinstance(first, Return)
    return first.value


def cpp_name(name: str) -> str:
    return {"new": "new_", "__tpy_init": "given_init"}.get(name, name)


def files(*functions: FunctionDecl, results: dict[str, MirResult] | None = None,
          code: tuple[Stmt, ...] = (), globals: tuple[GlobalDecl, ...] = (),
          builtins: tuple[BuiltinDecl, ...] = BUILTINS, views: tuple[ClassDecl, ...] = VIEWS,
          **options: Any) -> dict[str, Sources]:
    start = func("__init__", body=code)
    numbered = (TWICE, SWAP, OUT, MORE, BRACED, TYPED, DIGIT, PAIR, PLUS, LENDS, BOUND, UNBOUND,
                FOREIGN, VOID, number(OTHER), number(start), *functions)
    program = Program((*map(Module, ("lib", "other", "headers", "builtins", "tpy")),
                       Module("main", start.id)), numbered, views, (),
                      (GlobalDecl(G, I32), *globals), "main", builtins)
    assert check(program) == ()
    given = results or {}
    return print_program(program, {f.id: given.get(f.id.name) or result(f) for f in numbered
                                   if f.native is None}, HOMES, cpp_name, is_kept, **options)


def body(fn: FunctionDecl, r: MirResult | None = None, more: tuple[FunctionDecl, ...] = (),
         **options: Any) -> str:
    results = {fn.id.name: r} if r is not None else None
    code = files(*more, fn, results=results, **options)["main"].code
    text = code[code.index(f" {fn.id.name}("):]
    return "\n".join(line.removeprefix("    ")
                     for line in text[text.index("\n") + 1:text.index("\n}\n")].split("\n"))


def f(*statements: Stmt, result: Any = I32, **locals: Any) -> Any:
    params = (("n", I32), ("b", BOOL))
    got = func("f", *params, result=result, body=statements)
    return number(FunctionDecl(got.id, got.params, result, statements, locals=tuple(
        LocalDecl(name, t) for name, t in locals.items()), may_interrupt=False), lambda n: 1)


def value(v: Any) -> str:
    return body(f(Return(v), result=I32 if not isinstance(v, Logic) and v.type == I32 else BOOL)
                ).removeprefix("return ").removesuffix(";")


def test_the_files_of_a_program() -> None:
    fib = func("fib", ("n", I32), result=I32)
    n = read("n")
    fib = FunctionDecl(fib.id, fib.params, I32, (
        If(less(n, num(2)), (Return(n),)),
        Return(add(call(fib.id, op("sub", n, num(1), checks=("overflow",)), gives=I32),
                   call(fib.id, op("sub", n, num(2), checks=("overflow",)), gives=I32)))),
                       may_interrupt=False)
    found = files(number(fib), code=(Store(G, call(fib.id, num(5), gives=I32)),))
    assert list(found) == ["other", "main"]
    assert found["main"].header == """\
// Generated by TurboPython Compiler
#pragma once

#include <tpy/tpy.hpp>

namespace app::prog {

extern int32_t G;

int32_t fib(int32_t n);
void __tpy_init();

} // namespace app::prog
"""
    assert found["main"].code == """\
// Generated by TurboPython Compiler
#include "prog.hpp"

namespace app::prog {

int32_t G{};

int32_t fib(int32_t n) {
    if (n < 2) {
        return n;
    }
    return ::tpy::add_check<int32_t>(::app::prog::fib(::tpy::sub_check<int32_t>(n, 1)), \
::app::prog::fib(::tpy::sub_check<int32_t>(n, 2)));
}

void __tpy_init() {
    static bool __initialized = false;
    if (__initialized) return;
    __initialized = true;

    G = ::app::prog::fib(5);
}

} // namespace app::prog

int __tpy_main(int argc, char* argv[]) {
    ::tpy::init_sys_argv(argc, argv);
    ::app::prog::__tpy_init();
    return 0;
}

int main(int argc, char* argv[]) {
    return ::tpy::run_main(argc, argv, &__tpy_main);
}
"""


def test_a_function_of_another_module_brings_its_header() -> None:
    found = files(code=(ExprStmt(call(OTHER.id, num(1), gives=I32)),))
    assert '#include "prog.hpp"\n#include "other.hpp"\n' in found["main"].code
    assert "::app::other::new_(1);" in found["main"].code
    assert "int32_t new_(int32_t n) {" in found["other"].code
    assert "__tpy_init" not in found["other"].header
    assert "main(" not in found["other"].code


def test_a_program_for_a_host_has_no_main() -> None:
    code = files(main=False)["main"].code
    assert "int __tpy_main(" in code and "int main(" not in code


@pytest.mark.parametrize("v, text", [
    (num(-2**31), "-2147483647 - 1"),
    (op("neg", num(-2**31), checks=("overflow",)), "::tpy::neg_check<int32_t>(-2147483647 - 1)"),
    (less(num(-2**31), num(-1)), "(-2147483647 - 1) < -1"),
    (op("sub", num(1), num(2), checks=("overflow",)), "::tpy::sub_check<int32_t>(1, 2)"),
    (num(-3), "-3"),
    (op("neg", num(3), checks=("overflow",)), "::tpy::neg_check<int32_t>(3)"),
    (op("not", less(num(1), num(2)), type=BOOL), "!(1 < 2)"),
    (op("not", read("b"), type=BOOL), "!b"),
    (op("eq", less(num(1), num(2)), read("b"), type=BOOL), "(1 < 2) == b"),
    (op("eq", op("not", read("b"), type=BOOL), read("b"), type=BOOL), "!b == b"),
    (Logic(LogicOp.AND, Logic(LogicOp.AND, read("b"), read("b")), read("b")), "b && b && b"),
    (Logic(LogicOp.OR, Logic(LogicOp.AND, read("b"), read("b")), less(num(1), num(2))),
     "(b && b) || 1 < 2"),
    (Logic(LogicOp.AND, read("b"), Logic(LogicOp.OR, read("b"), read("b"))), "b && (b || b)"),
    # A text takes names, constants and calls as they are, the rest in parentheses. What
    # stands around it is never sure what is in it.
    (call(TWICE.id, num(1), gives=I32), "((1 + 1))"),
    (call(SWAP.id, num(-1), read("n"), gives=I32), "(sub(n, (-1)))"),
    (call(PLUS.id, num(-2**31), gives=I32), "((-2147483647 - 1) + 1)"),
    (call(SWAP.id, Read(G), call(OTHER.id, num(-1), gives=I32), gives=I32),
     "(sub(::app::other::new_(-1), G))"),
    (call(PLUS.id, call(PLUS.id, add(num(1), num(2)), gives=I32), gives=I32),
     "((::tpy::add_check<int32_t>(1, 2) + 1) + 1)"),
    (call(BRACED.id, num(1), gives=I32), "(f({1}, 1))"),
    (call(OTHER.id, call(PAIR.id, num(1), num(2), gives=I32), gives=I32),
     "::app::other::new_((g(1), 2))"),
    (less(call(PLUS.id, num(1), gives=I32), add(num(1), call(PLUS.id, num(2), gives=I32))),
     "(1 + 1) < ::tpy::add_check<int32_t>(1, (2 + 1))"),
    (Logic(LogicOp.AND, read("b"), less(call(PLUS.id, num(1), gives=I32), num(2))),
     "b && (1 + 1) < 2"),
    (less(add(num(1), num(2)), Block((), num(3))), "::tpy::add_check<int32_t>(1, 2) < 3"),
])
def test_values(v: Value, text: str) -> None:
    assert value(v) == text


def test_an_operand_that_runs_first_stands_before_the_statement() -> None:
    fn = f(Return(add(call(OTHER.id, num(1), gives=I32), read("n"))))
    assert body(fn, result(fn, saved=(1,))) == """\
{
    int32_t __s0 = ::app::other::new_(1);
    return ::tpy::add_check<int32_t>(__s0, n);
}"""
    # A variable that begins there has to outlive the statement.
    fn = f(Store(Local("x"), add(read("n"), num(1))), Return(read("x")), x=I32)
    assert body(fn, result(fn, saved=(0,), slots={"x": starts(fn.statements[0])})) == """\
int32_t x = ({ int32_t __s0 = n; ::tpy::add_check<int32_t>(__s0, 1); });
return x;"""


def test_one_of_a_condition_runs_each_time() -> None:
    fn = f(While(less(read("n"), num(1)), ()), Return(num(1)))
    r = result(fn, saved=(0,), unit=fn.statements[0].cond.number)
    assert body(fn, r) == "while (({ int32_t __s0 = n; __s0 < 1; })) {\n}\nreturn 1;"


def test_one_of_a_right_side_runs_only_with_it() -> None:
    for op, sign in ((LogicOp.AND, "&&"), (LogicOp.OR, "||")):
        v = Logic(op, read("b"), less(read("n"), num(1)))
        fn = f(Return(v), result=BOOL)
        assert body(fn, result(fn, saved=(1,), unit=v_of(fn).b.number)) == (
            f"return b {sign} ({{ int32_t __s0 = n; __s0 < 1; }});")


def test_one_of_the_value_of_a_block_runs_after_its_steps() -> None:
    block = Block((ExprStmt(call(OTHER.id, num(1), gives=I32)),), add(read("n"), num(2)))
    fn = f(Return(block))
    last = v_of(fn).value
    assert body(fn, result(fn, saved=(last.args[0].number,), unit=last.number)) == """\
::app::other::new_(1);
{
    int32_t __s0 = n;
    return ::tpy::add_check<int32_t>(__s0, 2);
}"""
    fn = f(Return(less(block, num(3))), result=BOOL)
    last = v_of(fn).args[0].value
    assert body(fn, result(fn, saved=(last.args[0].number,), unit=last.number)) == (
        "return ({ ::app::other::new_(1); int32_t __s0 = n; "
        "::tpy::add_check<int32_t>(__s0, 2); }) < 3;")


def test_a_value_that_nothing_takes_is_marked_so() -> None:
    fn = f(ExprStmt(less(read("n"), num(1))), ExprStmt(read("n")),
           ExprStmt(call(OTHER.id, num(1), gives=I32)), result=UNIT)
    assert body(fn) == "(void)(n < 1);\n(void)n;\n::app::other::new_(1);"
    fn = f(ExprStmt(call(PLUS.id, num(1), gives=I32)), ExprStmt(num(-1)), result=UNIT)
    assert body(fn) == "(void)(1 + 1);\n(void)(-1);"


def test_a_text_takes_a_comparison_in_parentheses() -> None:
    flag = FunctionDecl(FuncId("lib", None, "flag"), (ParamDecl("b", BOOL),), BOOL, NativeFunction(
        Effects(), {"cpp": Binding(BindingKind.TEMPLATE, "!{0}")}), may_interrupt=False)
    for v, text in ((less(num(1), num(2)), "(1 < 2)"), (read("b"), "b"),
                    (Logic(LogicOp.OR, read("b"), read("b")), "(b || b)"),
                    (op("not", read("b"), type=BOOL), "(!b)")):
        fn = f(Return(call(flag.id, v, gives=BOOL)), result=BOOL)
        assert body(fn, None, more=(flag,)) == f"return (!{text});"


def test_a_text_without_a_result_is_a_statement() -> None:
    out = call(OUT.id, num(1), gives=UNIT)
    assert body(f(ExprStmt(out), result=UNIT)) == "cout << 1;"
    fn = f(ExprStmt(Block((ExprStmt(out),), out)), result=UNIT)
    assert body(fn) == "cout << 1;\ncout << 1;"
    # Where a value is needed, it is one that nobody can use.
    assert body(f(Return(out), result=UNIT)) == "return (void)(cout << 1);"
    # The call decides, whatever the function is declared to give: a T may be `None`.
    gives = replace(OUT, id=FuncId("lib", None, "gives"), result=TypeVar("T"),
                    type_params=(TypeParam("T"),))
    for t, text in ((UNIT, "cout << 1;"), (I32, "(void)(cout << 1);")):
        fn = f(ExprStmt(call(gives.id, num(1), types=(t,), gives=t)), result=UNIT)
        assert body(fn, None, more=(gives,)) == text


def test_operands_of_a_text_that_run_first() -> None:
    v = call(SWAP.id, add(NEW, read("n")), add(read("n"), num(2)), gives=I32)
    fn = f(ExprStmt(v), result=UNIT)
    ran = [a.number for a in fn.statements[0].value.args]
    assert body(fn, result(fn, saved=tuple(ran))) == """\
{
    int32_t __s0 = ::tpy::add_check<int32_t>(::app::other::new_(1), n);
    int32_t __s1 = ::tpy::add_check<int32_t>(n, 2);
    (void)(sub(__s1, __s0));
}"""


def test_a_variable_starts_with_the_whole_of_a_text() -> None:
    pair = call(PAIR.id, num(1), num(2), gives=I32)
    of_two = f(Return(add(pair, num(3))))
    [left, _] = of_two.statements[0].value.args
    assert "int32_t __s0 = (g(1), 2);" in body(of_two, result(of_two, saved=(left.number,)))
    fn = f(Store(Local("x"), pair), Store(Local("x"), pair), Store(G, pair), result=UNIT, x=I32)
    assert body(fn, result(fn, slots={"x": starts(fn.statements[0])})) == (
        "int32_t x = (g(1), 2);\nx = (g(1), 2);\nG = (g(1), 2);")


def test_a_variable_is_declared_where_it_lives() -> None:
    x = Local("x")
    fn = f(If(read("b"), (Store(x, num(1)),), (Store(x, num(2)),)), Return(Read(x)), x=I32)
    assert body(fn, result(fn, slots={"x": stands(fn.statements[0])})) == """\
int32_t x;
if (b) {
    x = 1;
} else {
    x = 2;
}
return x;"""
    fn = f(If(read("b"), (Store(x, num(1)),)), Return(num(1)), x=I32)
    inside = starts(fn.statements[0].then[0])
    assert "if (b) {\n    int32_t x = 1;\n}" in body(fn, result(fn, slots={"x": inside}))


def test_the_source_stands_above_a_function() -> None:
    fn = f(Return(num(1)))
    source = Source({fn.id: ["def f():"]}, {fn.id: ["def f():", "", "    return 1  # to \\"]})
    got = files(fn, sources={"main": source})["main"]
    assert "\n// def f():\nint32_t f(int32_t n, bool b);\n\n" in got.header
    assert ("\n// def f():\n//\n//     return 1  # to\nint32_t f(int32_t n, bool b) {\n"
            "    return 1;\n}\n") in got.code


def gaps(fn: Any, r: MirResult | None = None) -> list[tuple[int | None, str]]:
    """What has no C++: line and text of each."""
    with pytest.raises(Gaps) as e:
        body(fn, r)
    assert all(isinstance(g, NotPrinted) and g.function == fn.id for g in e.value.found)
    return [(g.line, g.what) for g in e.value.found]


@pytest.mark.parametrize("fn, text", [
    (PLUS, "(K + 1)"), (TWICE, "((K + K))"), (BOUND, None), (FOREIGN, None),
])
def test_what_a_native_function_gives_is_a_constant(fn: FunctionDecl, text: str | None) -> None:
    fn = replace(fn, id=replace(fn.id, name="known"), body=replace(
        fn.native, effects=Effects(True)))
    k, made = Global("main", None, "K"), Global("main", None, "MADE")
    given = (GlobalDecl(k, I32, final=True, value=num(3)),
             GlobalDecl(made, I32, final=True, value=call(fn.id, Read(k), gives=I32)))
    if text is None:
        with pytest.raises(Gaps) as e:
            files(fn, globals=given)
        assert [type(g) for g in e.value.found] == [NotPrinted]
    else:
        assert f"inline const int32_t MADE = {text};" in files(fn, globals=given)["main"].header


@pytest.mark.parametrize("v, what", [
    (Literal("a", Char()), "a constant of the type char"),
    (call(MORE.id, num(1), gives=I32), "the C++ text 'f({0}, {1})' of more"),
    (call(TYPED.id, num(1), gives=I32), "the C++ text 'static_cast<{cpp}>({0})' of typed"),
    # Python's `int` reads such a digit, the compiler's own reader of the text does not.
    (call(DIGIT.id, num(1), gives=I32), "the C++ text 'f({\u0660})' of digit"),
    (call(BOUND.id, num(1), gives=I32), "the native function bound"),
    (call(UNBOUND.id, num(1), gives=I32), "the native function unbound"),
    (call(FOREIGN.id, num(1), gives=I32), "foreign, whose module names a C++ header,"),
    (op("add", num(1), num(2)), "the operator + with these checks"),
])
def test_what_has_no_cpp_is_an_error(v: Value, what: str) -> None:
    assert gaps(f(ExprStmt(v), result=UNIT)) == [(1, what)]


I64, U8, U64, F32, F64 = FixedInt(64), FixedInt(8, False), FixedInt(64, False), Float(32), Float()


def of(sign: str, a: Value, b: Value, gives: Type, *checks: str) -> Value:
    return replace(op(sign, a, b, checks=checks), type=gives)


@pytest.mark.parametrize("v, cpp", [
    (Convert(num(1), I64), "static_cast<int64_t>(1)"),
    (Convert(read("n"), U8, True), "::tpy::int_cast_check<uint8_t>(n)"),
    (Convert(Literal(2.5, F64), I32, True), "::tpy::from_float_check<int32_t>(2.5)"),
    (of("floordiv", read("n"), num(7), I32), "::tpy::div_floor<int32_t>(n, 7)"),
    (of("floordiv", read("n"), read("n"), I32, "overflow", "zero_division"),
     "::tpy::div_check<int32_t>(n, n)"),
    (of("mod", read("n"), num(7), I32), "::tpy::mod_floor<int32_t>(n, 7)"),
    (of("mod", read("n"), read("n"), I32, "zero_division"), "::tpy::mod_check<int32_t>(n, n)"),
    # Of whole numbers the quotient is found in the largest type there is.
    (of("truediv", read("n"), num(2), F64),
     "::tpy::truediv(static_cast<int64_t>(n), static_cast<int64_t>(2))"),
    (of("truediv", Literal(1.0, F64), Literal(2.0, F64), F64), "1.0 / 2.0"),
    (of("truediv", Literal(1.0, F32), Literal(2.0, F32), F32, "zero_division"),
     "::tpy::truediv_f32(1.0f, 2.0f)"),
    # Floats are added up in the order that is written.
    (of("add", Literal(1.0, F64), of("add", Literal(2.0, F64), Literal(3.0, F64), F64), F64),
     "1.0 + (2.0 + 3.0)"),
    (of("mul", of("add", Literal(1.0, F64), Literal(2.0, F64), F64), Literal(-3.0, F64), F64),
     "(1.0 + 2.0) * -3.0"),
    (Literal(2**64 - 1, U64), "18446744073709551615u"),
    (Literal(-2**63, I64), "-9223372036854775807 - 1"),
    (Literal(1e300, F64), "1e+300"),
    (Literal(float("-inf"), F64), "-std::numeric_limits<double>::infinity()"),
    (Literal(float("inf"), F32), "std::numeric_limits<float>::infinity()"),
    (Literal(float("nan"), F64), "std::numeric_limits<double>::quiet_NaN()"),
    (of("floordiv", Literal(1.0, F32), Literal(2.0, F32), F32), "::tpy::floordiv_f32(1.0f, 2.0f)"),
    (of("mod", Literal(1.0, F32), Literal(2.0, F32), F32), "::tpy::fmod_f32(1.0f, 2.0f)"),
    *((of(sign, read("n"), num(1), BOOL), f"n {cpp} 1") for sign, cpp in (
        ("eq", "=="), ("ne", "!="), ("lt", "<"), ("le", "<="), ("gt", ">"), ("ge", ">="))),
])
def test_numbers(v: Value, cpp: str) -> None:
    assert body(f(Return(v), result=v.type)) == f"return {cpp};"


def test_a_long_sum_of_floats_is_written_once() -> None:
    """Twice at each level would be a million times here."""
    v: Value = Literal(1.0, F64)
    for _ in range(20):
        v = of("add", v, Literal(1.0, F64), F64)
    assert body(f(Return(v), result=F64)) == f"return {' + '.join(['1.0'] * 21)};"


def test_a_native_function_gets_a_constant_of_the_right_type() -> None:
    """C++ finds out which function is meant by the types of its arguments."""
    long = replace(OUT, id=FuncId("lib", None, "long"), params=(ParamDecl("a", I64),))
    fn = f(ExprStmt(call(long.id, Literal(1, I64), gives=UNIT)),
           ExprStmt(call(OUT.id, num(1), gives=UNIT)), result=UNIT)
    assert body(fn, more=(number(long),)) == "cout << static_cast<int64_t>(1);\ncout << 1;"


def test_a_type_without_cpp_stands_at_the_statement_that_needs_it() -> None:
    fn = f(Store(Local("s"), call(LENDS.id, gives=Char())), result=UNIT, s=Char())
    r = result(fn, slots={"s": starts(fn.statements[0])})
    assert gaps(fn, r) == [(1, "the type char")]


def test_everything_that_has_no_cpp_is_told() -> None:
    bound = call(BOUND.id, num(1), gives=I32)
    unbound = ExprStmt(call(UNBOUND.id, num(1), gives=I32))
    loop = While(read("b"), (unbound, Store(Local("x"), num(1)), unbound))
    fn = f(Store(Local("x"), bound), loop, If(read("b"), (), (unbound,)), result=UNIT, x=I32)
    lines = {n.number: k for k, n in enumerate(walk(fn.statements), 10) if isinstance(n, ExprStmt)}
    fn = replace(fn, lines=lines)
    assert gaps(fn, result(fn, slots={"x": starts(fn.statements[0])})) == [
        (None, "the native function bound"),
        *((line, "the native function unbound") for line in lines.values())]


def test_what_a_condition_has_says_nothing_about_its_statements() -> None:
    bad, worse = (less(call(g.id, num(1), gives=I32), num(1)) for g in (BOUND, UNBOUND))
    what = [f"the native function {g.id.name}" for g in (BOUND, UNBOUND)]
    fn = f(If(bad, (ExprStmt(worse),)), result=UNIT)
    assert gaps(fn) == [(1, w) for w in what]
    fn = f(If(read("b"), (), (If(bad, (), (ExprStmt(worse),)),)), result=UNIT)
    assert gaps(fn) == [(1, w) for w in what]
    assert gaps(f(While(bad, (ExprStmt(worse),)), result=UNIT)) == [(1, w) for w in what]
    for at in range(3):
        source = Count(*(bad.args[0] if k == at else num(1) for k in range(3)))
        fn = f(ForEach(Local("i"), source, (ExprStmt(worse),)), result=UNIT, i=I32)
        assert gaps(fn, counts(fn, Counter.SAME)) == [(1, w) for w in what]


def test_an_answer_of_another_kind_is_an_error() -> None:
    fn = f(Return(add(read("n"), num(1))))
    r = result(fn)
    for saves, what in ((Saves(((0, Keep.VIEW),)),
                         "a value that runs early and is no copy"),
                        (Saves(((0, Keep.REF),)),
                         "a value that runs early and is no copy")):
        given = replace(r, saves=Table("saves", {**r.saves, fn.statements[0].number: saves}))
        assert gaps(fn, given) == [(1, what)]


def test_a_variable_of_a_module_without_cpp_does_not_hide_the_rest() -> None:
    fn = f(ExprStmt(call(BOUND.id, num(1), gives=I32)), result=UNIT)
    with pytest.raises(Gaps) as e:
        files(fn, globals=(GlobalDecl(Global("main", None, "S"), Char()),))
    assert [(g.function, g.what) for g in e.value.found] == [
        (None, "the type char"), (fn.id, "the native function bound")]


def test_functions_that_cpp_cannot_tell_apart_are_an_error() -> None:
    def g(number_: int, takes: Any) -> FunctionDecl:
        return number(FunctionDecl(FuncId("main", None, "g", number_), (ParamDecl("a", takes),),
                                   UNIT, (), may_interrupt=False))

    header = files(g(0, I32), g(1, BOOL))["main"].header
    assert "void g(int32_t a);\nvoid g(bool a);" in header
    with pytest.raises(Gaps, match="a second function g that takes the same types is not"):
        files(g(0, I32), g(1, I32))


def test_the_end_that_nothing_reaches_is_said_where_cpp_does_not_see_it() -> None:
    one, true, false = Return(num(1)), num(True, BOOL), num(False, BOOL)
    always = Logic(LogicOp.OR, read("b"), true)
    unreachable = "__builtin_unreachable();"
    for sees in (one, If(read("b"), (one,), (one,)), While(true, ()), If(true, (one,)),
                 If(false, (), (one,)), If(read("b"), (While(true, ()),), (If(true, (one,)),))):
        assert unreachable not in body(f(sees))
    assert unreachable not in body(f(If(always, (Return(),)), result=UNIT))
    for not_seen in (If(always, (one,)), While(always, (one,)),
                     If(read("b"), (one,), (If(always, (one,)),))):
        assert body(f(not_seen)).endswith(f"}}\n{unreachable}")


def counts(fn: FunctionDecl, counter: Counter, slot: Slot | None = None) -> MirResult:
    """The answers for a function that starts with a loop over `i`, which lives in the loop
    if nothing else is said."""
    loop = fn.statements[0].number
    r = result(fn, slots={"i": slot or Slot(BodyId(loop), 0, loop)})
    r.counter.put(loop, counter)
    return r


def loop(start: Value, stop: Value, step: Value, counter: Counter = Counter.SAME) -> str:
    fn = f(ForEach(Local("i"), Count(start, stop, step), (Continue(),)), result=UNIT, i=I32)
    return body(fn, counts(fn, counter))


def test_how_a_loop_over_numbers_goes() -> None:
    n = read("n")
    rest = " {\n    continue;\n}"
    # Constants stand in the loop; what is none is kept, so that it runs once and in order.
    assert loop(num(0), num(3), num(1)) == "for (int32_t i = 0; i < 3; ++i)" + rest
    assert loop(n, num(-2147483648), num(-1)) == (
        "int32_t __start0 = n;\n"
        "for (int32_t i = __start0; i > (-2147483647 - 1); --i)" + rest)
    assert loop(num(0), n, num(3)) == (
        "int32_t __stop0 = n;\n"
        "for (int32_t i = 0; i < __stop0; i = ::tpy::range_step(i, 3))" + rest)
    assert loop(num(9), num(0), num(-3)) == (
        "for (int32_t i = 9; i > 0; i = ::tpy::range_step(i, -3))" + rest)
    for step, text in ((n, "n"), (num(0), "0")):
        assert loop(num(0), num(9), step) == (
            f"int32_t __step0 = {text};\n"
            "::tpy::range_check_step_nonzero<int32_t>(__step0);\n"
            "for (int32_t i = 0; __step0 > 0 ? i < 9 : i > 9; "
            "i = ::tpy::range_step(i, __step0))" + rest)


def test_where_a_loop_counts_is_as_the_answer_says() -> None:
    assert loop(num(0), num(3), num(1), Counter.SEPARATE) == (
        "for (int32_t __i0 = 0; __i0 < 3; ++__i0) {\n    int32_t i = __i0;\n    continue;\n}")
    fn = f(ForEach(Local("i"), Count(num(0), num(3), num(1)), ()), Return(read("i")), i=I32)
    assert body(fn, counts(fn, Counter.SEPARATE, stands(fn.statements[0]))) == (
        "int32_t i;\nfor (int32_t __i0 = 0; __i0 < 3; ++__i0) {\n    i = __i0;\n}\nreturn i;")


def test_a_loop_that_a_break_leaves_has_an_end() -> None:
    true = num(True, BOOL)
    for left in (While(true, (Break(),)), While(true, (If(read("b"), (Break(),)),))):
        assert body(f(left)).endswith("}\n__builtin_unreachable();")


def test_a_variable_without_a_slot_is_an_error() -> None:
    fn = f(Store(Local("x"), num(1)), x=I32, result=UNIT)
    with pytest.raises(MissingAnswer, match="slots for x"):
        body(fn, result(fn))
    fn = f(Return(read("x")), x=I32)
    with pytest.raises(MissingAnswer, match="slots for x"):
        body(fn, result(fn))




def test_a_block_is_one_value_after_its_steps() -> None:
    block = Block((Store(Local("h0"), read("n")), Store(Local("h1"), NEW)),
                  less(read("h0"), read("h1")))
    fn = f(Return(op("not", block, type=BOOL)), result=BOOL, h0=I32, h1=I32)
    assert body(fn, result(fn, slots=in_block(v_of(fn).args[0]))) == (
        "return !({ int32_t h0 = n; int32_t h1 = ::app::other::new_(1); h0 < h1; });")
    # Where nothing is around it, they are statements.
    fn = f(Return(block), result=BOOL, h0=I32, h1=I32)
    assert body(fn, result(fn, slots=in_block(v_of(fn)))) == """\
{
    int32_t h0 = n;
    int32_t h1 = ::app::other::new_(1);
    return h0 < h1;
}"""


def in_block(b: Any) -> dict[str, Slot]:
    """Each step of a block stores to a variable first, which is declared there."""
    return {s.place.name: replace(starts(s, k), body=BodyId(b.number))
            for k, s in enumerate(b.body)}


NONE = Literal(None, UNIT)


@pytest.mark.parametrize("s, text", [
    (ExprStmt(Block((ExprStmt(NEW),), NONE)), "::app::other::new_(1);"),
    (ExprStmt(Block((ExprStmt(NEW),), read("n"))), "::app::other::new_(1);\n(void)n;"),
    (Return(Block((ExprStmt(NEW),), NONE)), "::app::other::new_(1);\nreturn;"),
    # What only a list further inside declares needs no braces around all.
    (ExprStmt(Block((ExprStmt(Block((Store(Local("x"), NEW),), NONE)), ExprStmt(num(2))), NONE)),
     "{\n    int32_t x = ::app::other::new_(1);\n}\n(void)2;"),
    (ExprStmt(Block((ExprStmt(num(2)),), Block((Store(Local("x"), NEW),), read("x")))),
     "(void)2;\n{\n    int32_t x = ::app::other::new_(1);\n    (void)x;\n}"),
    # The `return` is still there where a list goes on after it.
    (If(read("b"), (Return(Block((ExprStmt(num(1)),), NONE)),)),
     "if (b) {\n    (void)1;\n    return;\n}"),
])
def test_a_block_that_is_a_whole_statement(s: Stmt, text: str) -> None:
    fn = f(s, result=UNIT, **({"x": I32} if "int32_t x" in text else {}))
    slots = {k: v for b in walk(fn.statements) if isinstance(b, Block)
             and isinstance(b.body[0], Store) for k, v in in_block(b).items()}
    assert body(fn, result(fn, slots=slots)) == text


def test_what_is_declared_at_a_return_with_steps_is_declared_once() -> None:
    fn = f(Return(Block((Store(Local("x"), num(1)),), NONE)), ExprStmt(read("x")),
           result=UNIT, x=I32)
    at = fn.statements[0].number
    assert at is not None
    assert body(fn, result(fn, slots={"x": Slot(BodyId(), 0, at)})) == (
        "int32_t x;\nx = 1;\nreturn;\n(void)x;")


def test_a_variable_of_a_module_is_written_in_full_only_where_it_has_to_be() -> None:
    fn = f(Store(Local("x"), num(1)), Store(G, read("x")), result=UNIT, x=I32)
    assert body(fn, result(fn, slots={"x": starts(fn.statements[0])})) == "int32_t x = 1;\nG = x;"
    # A variable or a parameter of the function has its name.
    fn = f(Store(Local("G"), num(1)), Store(G, read("G")), result=UNIT, G=I32)
    assert body(fn, result(fn, slots={"G": starts(fn.statements[0])})) == (
        "int32_t G = 1;\n::app::prog::G = G;")
    fn = number(func("f", ("G", I32), body=(Store(G, read("G")),)))
    assert "    ::app::prog::G = G;\n" in files(fn)["main"].code
    # So has one of another module.
    theirs = Global("other", None, "G")
    assert body(f(ExprStmt(Read(theirs)), result=UNIT), globals=(GlobalDecl(theirs, I32),)
                ) == "(void)::app::other::G;"


def test_every_name_of_the_program_is_written_as_the_caller_says() -> None:
    # A local, a parameter, a function and a variable of the module.
    fn = f(Store(Local("new"), num(1)), ExprStmt(read("new")), result=UNIT, new=I32)
    assert body(fn, result(fn, slots={"new": starts(fn.statements[0])})) == (
        "int32_t new_ = 1;\n(void)new_;")
    fn = number(func("new", ("new", I32), body=(ExprStmt(read("new")),)))
    assert "void new_(int32_t new_);" in files(fn)["main"].header
    assert "void given_init();" in files(number(func("__tpy_init")))["main"].header


def test_an_if_in_an_else_goes_on_with_it() -> None:
    def chain(*last: Stmt) -> Any:
        return f(If(read("b"), (Return(num(1)),), (
            If(less(read("n"), num(1)), (Return(num(2)),), last),)), Return(num(4)), x=I32)

    fn = chain(Return(num(3)))
    assert body(fn) == """\
if (b) {
    return 1;
} else if (n < 1) {
    return 2;
} else {
    return 3;
}
return 4;"""
    # What follows that `if` belongs to the `else`.
    fn = f(If(read("b"), (), (If(less(read("n"), num(1)), ()), ExprStmt(num(3)))), result=UNIT)
    assert body(fn) == "if (b) {\n} else {\n    if (n < 1) {\n    }\n    (void)3;\n}"
    # A variable that lives in the `else` has to stand before the `if`.
    fn = f(If(read("b"), (), (If(less(Block((Store(Local("x"), num(1)),), read("x")), num(1)),
                                 (Store(Local("x"), num(2)),)),)), result=UNIT, x=I32)
    r = result(fn, slots={"x": stands(fn.statements[0].orelse[0])})
    assert body(fn, r) == """\
if (b) {
} else {
    int32_t x;
    if (({ x = 1; x; }) < 1) {
        x = 2;
    }
}"""


def test_variables_are_declared_in_the_order_of_their_places() -> None:
    x, y = Local("x"), Local("y")
    fn = f(Store(x, num(1)), Store(y, num(2)), result=UNIT, x=I32, y=I32)
    [a, b] = fn.statements
    r = result(fn, slots={"x": starts(a), "y": starts(b, 1)})
    assert body(fn, r) == "int32_t x = 1;\nint32_t y = 2;"
    r = result(fn, slots={"x": starts(a, 1), "y": stands(a)})
    assert body(fn, r) == "int32_t y;\nint32_t x = 1;\ny = 2;"


def test_what_the_value_itself_names_stands_before_a_variable_that_starts() -> None:
    x, y = Local("x"), Local("y")
    fn = f(Store(y, Block((Store(x, num(1)),), read("x"))), Store(x, num(2)), result=UNIT,
           x=I32, y=I32)
    [s, _] = fn.statements
    assert body(fn, result(fn, slots={"x": stands(s), "y": starts(s, 1)})) == (
        "int32_t x;\nint32_t y = ({ x = 1; x; });\nx = 2;")
    fn = f(Store(x, Block((Store(x, num(1)),), read("x"))), result=UNIT, x=I32)
    assert body(fn, result(fn, slots={"x": stands(fn.statements[0])})) == (
        "int32_t x;\nx = ({ x = 1; x; });")


def test_a_variable_starts_once_while_others_wait() -> None:
    x, y = Local("x"), Local("y")
    fn = f(Store(x, num(1)), Store(x, add(read("n"), num(2))), Store(y, num(3)), result=UNIT,
           x=I32, y=I32)
    left = fn.statements[1].value.args[0].number
    r = result(fn, saved=(left,), unit=fn.statements[1].number,
               slots={"x": starts(fn.statements[0]), "y": starts(fn.statements[2], 1)})
    assert body(fn, r) == """\
int32_t x = 1;
{
    int32_t __s0 = n;
    x = ::tpy::add_check<int32_t>(__s0, 2);
}
int32_t y = 3;"""


@pytest.mark.parametrize("slot", [
    Slot(BodyId(), 0, 1, static=True), Slot(BodyId(), 0, 1, optional=True)])
def test_a_slot_of_another_kind_is_an_error(slot: Slot) -> None:
    fn = f(Store(Local("x"), num(1)), result=UNIT, x=I32)
    assert gaps(fn, result(fn, slots={"x": slot})) == [
        (None, "the variable x, which is static or starts empty,")]


def test_a_variable_that_only_the_value_of_a_block_names_is_declared() -> None:
    inner = Block((Store(Local("x"), num(1)),), read("x"))
    fn = f(Return(Block((ExprStmt(num(1)),), inner)), x=I32)
    block = fn.statements[0].value
    slots = {"x": replace(stands(block.value), body=BodyId(block.number))}
    assert body(fn, result(fn, slots=slots)) == """\
{
    (void)1;
    int32_t x;
    x = 1;
    return x;
}"""


def test_a_block_of_a_call_without_a_result_is_no_unused_value() -> None:
    fn = f(ExprStmt(Block((ExprStmt(num(1)),), call(VOID.id, gives=UNIT))), result=UNIT)
    assert body(fn) == "(void)1;\n::app::other::nothing();"


def test_types_of_numbers() -> None:
    odd = number(func("odd", ("a", FixedInt(8, signed=False)), ("b", FixedInt(64)), ("c", BOOL),
                      body=()))
    assert "void odd(uint8_t a, int64_t b, bool c);" in files(odd)["main"].header


# --------------------------------------------- types as the library names them

def test_a_type_has_the_name_that_the_library_declares() -> None:
    # The function `Num` of the program is in the namespace where the type is written.
    num_ = number(func("Num", ("n", BigInt()), body=()))
    r = replace(result(num_), storage=Table("storage", {"n": Storage.VIEW}))
    show = number(func("show", ("a", I32), ("b", FixedInt(64)), ("c", Float()), ("s", STR),
                       body=()))
    r2 = replace(result(show), storage=Table("storage", {"s": Storage.VIEW}))
    big = GlobalDecl(Global("main", None, "B"), BigInt())
    header = files(num_, show, results={"Num": r, "show": r2}, globals=(big,),
                   views=named_views(StrView="::my::View"),
                   builtins=named(int="::Num", int32="::Real", int64="::long int",
                                  float="::std::float64_t"))["main"].header
    assert "extern ::Num B;" in header
    assert "void Num(const ::Num& n);" in header
    assert "void show(::Real a, long int b, std::float64_t c, ::my::View s);" in header


@pytest.mark.parametrize("declared, cpp", [
    # What a function `new` of the program is called: only a word of C++ itself hides nothing.
    ("::new_", "::new_"), ("::long_", "::long_"), ("::My", "::My"), ("::std::byte", "std::byte"),
    ("::long int", "long int"), ("::int32_t", "int32_t"),
    # Its first word is no name of the program where a namespace is.
    ("::new_::T", "::new_::T"), ("::standard::T", "::standard::T"), ("::stdx::T", "::stdx::T")])
def test_what_stands_before_a_declared_name(declared: str, cpp: str) -> None:
    g = GlobalDecl(Global("main", None, "X"), FixedInt(64))
    assert f"extern {cpp} X;" in files(globals=(g,), builtins=named(int64=declared))["main"].header


@pytest.mark.parametrize("t, name", [
    (BigInt(), "int"), (FixedInt(8), "int8"), (Float(), "float"), (BOOL, "bool")])
def test_a_result_and_a_variable_have_the_declared_name(t: Type, name: str) -> None:
    fn = func("f", ("n", t), result=t, body=(Store(Local("a"), read("n")), Return(read("a"))))
    fn = number(replace(fn, locals=(LocalDecl("a", t),)))
    r = replace(result(fn, slots={"a": starts(fn.statements[0])}), storage=Table(
        "storage", {"n": Storage.VIEW, "a": Storage.OWN} if t == BigInt() else {}))
    found = files(fn, results={"f": r}, builtins=named(**{name: "::my::Own"}))["main"]
    assert "\n::my::Own f(" in found.code and "\n::my::Own f(" in found.header
    assert "\n    ::my::Own a = n;\n" in found.code


def test_an_int_that_becomes_a_number_of_fixed_size_has_its_declared_name() -> None:
    small = FixedInt(8)
    fn = number(func("f", ("n", BigInt()), result=small, body=(
        Return(Convert(read("n"), small, True)),)))
    r = replace(result(fn), storage=Table("storage", {"n": Storage.VIEW}))
    assert body(fn, r, builtins=named(int8="::Small")) == (
        "return n.to_fixed_check<::Small>();")


def test_a_loop_has_the_declared_names() -> None:
    def printed(t: Type, step: Value) -> str:
        fn = number(replace(
            func("f", ("n", t), result=UNIT, body=(
                ForEach(Local("i"), Count(num(0, t), read("n"), step), (Continue(),)),)),
            locals=(LocalDecl("i", t),)), lambda n: 1)
        r = replace(counts(fn, Counter.SEPARATE), storage=Table(
            "storage", {"n": Storage.VIEW, "i": Storage.OWN} if t == BigInt() else {}))
        return body(fn, r, builtins=named(int="::my::Int", int32="::Whole"))

    assert printed(BigInt(), read("n")) == """\
::my::Int __stop0 = n;
::my::Int __step0 = n;
::tpy::range_check_step_nonzero<::my::Int>(__step0);
for (::my::Int __i0 = ::my::Int(0); __step0 > 0 ? __i0 < __stop0 : __i0 > __stop0; \
__i0 += __step0) {
    ::my::Int i = __i0;
    continue;
}"""
    assert printed(I32, num(1)) == """\
::Whole __stop0 = n;
for (::Whole __i0 = 0; __i0 < __stop0; ++__i0) {
    ::Whole i = __i0;
    continue;
}"""


def test_constants_and_conversions_have_the_declared_name() -> None:
    names = named(int="::my::Int", int8="::Small", int64="::long int", float="::Real",
                  int32="::Whole")

    def one(v: Any) -> str:
        return body(f(Return(v), result=v.type), builtins=names).removeprefix("return ")

    assert one(num(5, BigInt())) == "::my::Int(5);"
    assert one(num(2**70, BigInt())) == f'::my::Int::from_str("{2**70}");'
    assert one(Convert(read("n"), BigInt())) == "::my::Int(n);"
    assert one(Convert(read("n"), FixedInt(64))) == "static_cast<long int>(n);"
    assert one(Convert(read("n"), FixedInt(8), True)) == "::tpy::int_cast_check<::Small>(n);"
    assert one(add(read("n"), num(1))) == "::tpy::add_check<::Whole>(n, 1);"
    for sign, checks, text in (("floordiv", (), "div_floor"), ("mod", (), "mod_floor"),
                               ("floordiv", ("zero_division",), "div_check"),
                               ("mod", ("zero_division",), "mod_check")):
        assert one(op(sign, read("n"), num(2), checks=checks)) == f"::tpy::{text}<::Whole>(n, 2);"
    # Where C++ takes the type from the constant.
    small = replace(TWICE, params=(ParamDecl("a", FixedInt(8)),), result=FixedInt(8),
                    id=replace(TWICE.id, name="small"))
    fn = f(Return(call(small.id, num(5, FixedInt(8)), gives=FixedInt(8))), result=FixedInt(8))
    assert body(fn, more=(small,), builtins=names) == (
        "return ((static_cast<::Small>(5) + static_cast<::Small>(5)));")
    assert one(Literal(float("inf"), Float())) == "std::numeric_limits<::Real>::infinity();"
    assert one(replace(op("truediv", read("n"), num(2)), type=Float())) == (
        "::tpy::truediv(static_cast<long int>(n), static_cast<long int>(2));")


def test_a_type_that_the_library_gives_no_name_is_an_error() -> None:
    fn = number(func("f", result=I32, body=(Return(num(1)),)))
    without = tuple(b for b in BUILTINS if b.type != I32)
    for builtins in (named(int32=None), without):
        with pytest.raises(Gaps, match="the type int32 is not"):
            files(fn, builtins=builtins)


def test_a_view_that_the_library_does_not_name_is_an_error() -> None:
    """Never a reference, which cannot be pointed elsewhere. An `int` is lent as one."""
    fn = number(func("f", ("s", STR), body=()))
    r = replace(result(fn), storage=Table("storage", {"s": Storage.VIEW}))
    for views in ((), named_views(StrView=None)):
        with pytest.raises(Gaps, match="a view of the type str is not"):
            files(fn, results={"f": r}, views=views)


def test_a_char_is_refused_though_the_library_names_it() -> None:
    char = BuiltinDecl(ClassId("tpy", "char"), Char(), cpp_type("::char"))
    with pytest.raises(Gaps, match="the type char is not"):
        files(globals=(GlobalDecl(Global("main", None, "C"), Char()),),
              builtins=(*BUILTINS, char))


# ---------------------------------------------------- numbers of the type `int`

BIG = BigInt()


def of_big(v: Value, gives: Type = BIG) -> str:
    """`v` as the result of a function with the parameters `a` and `b`, and `k`, an int32."""
    fn = number(func("f", ("a", BIG), ("b", BIG), ("k", I32), result=gives, body=(Return(v),)))
    r = replace(result(fn), storage=Table("storage", dict.fromkeys("ab", Storage.VIEW)))
    return body(fn, r).removeprefix("return ").removesuffix(";")


@pytest.mark.parametrize("n, text", [
    (0, "(0)"), (-1, "(-1)"), (2**31 - 1, "(2147483647)"), (1 - 2**31, "(-2147483647)"),
    (-2**31, "(static_cast<int64_t>(-2147483648LL))"),
    (10**10, "(static_cast<int64_t>(10000000000LL))"),
    (2**63 - 1, "(static_cast<int64_t>(9223372036854775807LL))"),
    (1 - 2**63, "(static_cast<int64_t>(-9223372036854775807LL))"),
    (-2**63, "(static_cast<int64_t>(-9223372036854775807LL - 1))"),
    (2**63, '::from_str("9223372036854775808")'),
    (-2**63 - 1, '::from_str("-9223372036854775809")'),
])
def test_a_constant_of_the_type_int(n: int, text: str) -> None:
    assert of_big(num(n, BIG)) == f"::tpy::BigInt{text}"


def test_operations_on_numbers_of_the_type_int() -> None:
    a, b, k = read("a"), read("b"), read("k")

    def big(name: str, *args: Value) -> Value:
        return op(name, *args, type=BIG)

    total = big("add", a, b)
    for v, text in (
            (total, "a + b"), (big("sub", a, big("sub", b, a)), "a - (b - a)"),
            (big("sub", big("sub", a, b), a), "a - b - a"),
            (big("mul", total, a), "(a + b) * a"), (big("add", a, big("mul", a, b)), "a + a * b"),
            (big("floordiv", a, b), "a / b"), (big("mod", a, big("mul", a, b)), "a % (a * b)"),
            (big("mul", a, big("floordiv", a, b)), "a * (a / b)"),
            (big("neg", total), "-(a + b)"), (big("neg", big("neg", a)), "-(-a)"),
            (Convert(k, BIG), "::tpy::BigInt(k)"),
            (big("add", a, Convert(k, BIG)), "a + ::tpy::BigInt(k)")):
        assert of_big(v) == text
    # The function looks for both itself, whatever is known of the operands.
    for checks in ((), ("overflow",), ("overflow", "zero_division")):
        assert of_big(op("truediv", a, b, type=Float(), checks=checks), Float()) == (
            "::tpy::truediv(a, b)")
    assert of_big(less(total, num(1, BIG)), BOOL) == "(a + b) < ::tpy::BigInt(1)"
    assert of_big(Convert(a, I32, True), I32) == "a.to_fixed_check<int32_t>()"
    assert of_big(Convert(total, FixedInt(8, False), True), FixedInt(8, False)) == (
        "(a + b).to_fixed_check<uint8_t>()")
    assert of_big(Convert(total, Float(), True), Float()) == "static_cast<double>(a + b)"
    assert of_big(Convert(a, Float(32), True), Float(32)) == (
        "static_cast<float>(static_cast<double>(a))")


def test_what_has_no_cpp_on_numbers_of_the_type_int() -> None:
    """A conversion that is not checked where it can fail is none of them."""
    a = read("a")
    for v, what in ((Convert(a, Float()), "this conversion of an int"),
                    (Convert(a, I32), "this conversion of an int"),
                    (Convert(num(1.5, Float()), BIG, True), "this conversion of an int"),
                    (op("bitand", a, a, type=BIG), "the operator & on numbers of the type int")):
        with pytest.raises(Gaps, match=what):
            of_big(v, v.type)


def test_a_variable_of_the_type_int_looks_at_another_or_has_its_own() -> None:
    fn = func("f", ("n", BIG), ("new", BIG), result=BIG, body=(
        Store(Local("a"), read("n")), Store(Local("b"), read("new")),
        Store(Local("new"), read("a")), Return(op("add", read("b"), read("new"), type=BIG))))
    fn = number(replace(fn, locals=(LocalDecl("a", BIG), LocalDecl("b", BIG))))
    r = replace(
        result(fn, slots={x: starts(s, k) for k, (x, s) in enumerate(zip("ab", fn.statements))}),
        storage=Table("storage", {"n": Storage.VIEW, "new": Storage.OWN, "a": Storage.VIEW,
                                  "b": Storage.OWN}))
    found = files(fn, results={"f": r}, globals=(GlobalDecl(Global("main", None, "B"), BIG),))
    head = "::tpy::BigInt f(const ::tpy::BigInt& n, const ::tpy::BigInt& __param_new_)"
    assert f"{head};" in found["main"].header
    assert "extern ::tpy::BigInt B;" in found["main"].header
    assert head + """ {
    ::tpy::BigInt new_ = __param_new_;
    const ::tpy::BigInt& a = n;
    ::tpy::BigInt b = new_;
    new_ = a;
    return b + new_;
}""" in found["main"].code
    # Whoever printed one without an answer would guess.
    with pytest.raises(MissingAnswer):
        files(fn, results={"f": replace(r, storage=Table("storage"))})


def test_a_saved_number_of_the_type_int_is_a_copy() -> None:
    fn = number(func("f", ("a", BIG), result=BIG, body=(
        Return(op("add", read("a"), num(1, BIG), type=BIG)),)))
    r = result(fn)
    r = replace(r, storage=Table("storage", {"a": Storage.VIEW}), saves=Table("saves", {
        **r.saves, fn.statements[0].number: Saves(((0, Keep.OWN),))}))
    assert body(fn, r) == """\
{
    ::tpy::BigInt __s0 = a;
    return __s0 + ::tpy::BigInt(1);
}"""


def test_how_a_loop_over_numbers_of_the_type_int_goes() -> None:
    def printed(start: Value, stop: Value, step: Value, counter: Counter = Counter.SAME,
                moved: bool = False) -> str:
        fn = number(replace(
            func("f", ("n", BIG), result=UNIT,
                 body=(ForEach(Local("i"), Count(start, stop, step), (Continue(),)),)),
            locals=(LocalDecl("i", BIG),)), lambda n: 1)
        return body(fn, replace(counts(fn, counter), moves=Table(
            "moves", {k: moved for _, k in reads_given(fn)}), storage=Table(
            "storage", {"n": Storage.VIEW, "i": Storage.OWN})))

    n, rest = read("n"), " {\n    continue;\n}"
    assert printed(num(0, BIG), n, num(1, BIG)) == (
        "::tpy::BigInt __stop0 = n;\n"
        "for (::tpy::BigInt i = ::tpy::BigInt(0); i < __stop0; ++i)" + rest)
    # A constant that each round needs is made once. There is no limit that the next number passes.
    assert printed(n, num(9, BIG), num(-1, BIG)) == (
        "::tpy::BigInt __start0 = n;\n::tpy::BigInt __stop0 = ::tpy::BigInt(9);\n"
        "for (::tpy::BigInt i = std::move(__start0); i > __stop0; --i)" + rest)
    assert printed(num(0, BIG), n, num(3, BIG)) == (
        "::tpy::BigInt __stop0 = n;\n::tpy::BigInt __step0 = ::tpy::BigInt(3);\n"
        "for (::tpy::BigInt i = ::tpy::BigInt(0); i < __stop0; i += __step0)" + rest)
    assert printed(num(0, BIG), n, n) == (
        "::tpy::BigInt __stop0 = n;\n::tpy::BigInt __step0 = n;\n"
        "::tpy::range_check_step_nonzero<::tpy::BigInt>(__step0);\n"
        "for (::tpy::BigInt i = ::tpy::BigInt(0); __step0 > 0 ? i < __stop0 : i > __stop0; "
        "i += __step0)" + rest)
    assert printed(num(0, BIG), n, num(1, BIG), Counter.SEPARATE) == (
        "::tpy::BigInt __stop0 = n;\n"
        "for (::tpy::BigInt __i0 = ::tpy::BigInt(0); __i0 < __stop0; ++__i0) {\n"
        "    ::tpy::BigInt i = __i0;\n    continue;\n}")
    assert printed(n, n, num(1, BIG), Counter.SEPARATE).split("\n")[2] == (
        "for (::tpy::BigInt __i0 = std::move(__start0); __i0 < __stop0; ++__i0) {")
    assert printed(n, n, n, moved=True).split("\n")[:3] == [
        f"::tpy::BigInt __{name}0 = std::move(n);" for name in ("start", "stop", "step")]
