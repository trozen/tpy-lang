"""Small programs over int32 and bool for the tests of the analysis."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from thir_samples import BOOL, I32, call, func, num, op, read
from tpy_analyze import Analysis, analyze
from tpy_thir import (
    Binding, BindingKind, Effects, Failure, FuncId, FunctionDecl, Global,
    GlobalDecl, LocalDecl, Logic, LogicOp, Module, NativeFunction, Op, ParamDecl,
    Program, Read, Return, Stmt, Store, Type, Value, check, number,
)

G, H = Global("main", None, "G"), Global("main", None, "H")


def effects(**what: Any) -> Effects:
    """That and nothing else."""
    return Effects(**{"known": True, "fails": frozenset(), **what})


def native(name: str, effects: Effects) -> FunctionDecl:
    return FunctionDecl(FuncId("lib", None, name), (ParamDecl("n", I32),), I32, NativeFunction(
        effects, {"cpp": Binding(BindingKind.TEMPLATE, name + "({0})")}), may_interrupt=False)


# Does what it likes; only writes something out; only fails; only gives a number.
ANY = native("any", Effects())
SAY = native("say", effects(output=True))
# Says nothing of what it does but that it never fails.
HIDES = native("hides", Effects(fails=frozenset()))
FAILS = native("fails", effects(fails=frozenset({Failure.ANY})))
RAISES_A = native("raises_a", effects(fails=frozenset({"A"})))
RAISES_B = native("raises_b", effects(fails=frozenset({"B"})))
PURE = native("pure", effects())
# `G = n; return n`, and one that reads it.
SET = func("set", ("n", I32), result=I32, body=(Store(G, read("n")), Return(read("n"))))
GET = func("get", ("n", I32), result=I32, body=(Return(Read(G)),))
TWO = replace(PURE, id=FuncId("lib", None, "two"), params=(
    ParamDecl("a", I32), ParamDecl("b", I32)))
LIBRARY = (ANY, SAY, HIDES, FAILS, RAISES_A, RAISES_B, PURE, SET, GET, TWO)


def of(f: FunctionDecl, n: int = 1) -> Value:
    return call(f.id, num(n), gives=f.result)


def add(a: Value, b: Value) -> Op:
    return op("add", a, b, checks=("overflow",))


def less(a: Value, b: Value) -> Op:
    return op("lt", a, b, type=BOOL)


def both(a: Value, b: Value) -> Logic:
    return Logic(LogicOp.AND, a, b)


def f(*body: Stmt, result: Type = I32, params: tuple[tuple[str, Type], ...] = (("n", I32),),
      **locals: Type) -> FunctionDecl:
    got = func("f", *params, result=result, body=body)
    return FunctionDecl(got.id, got.params, result, body, locals=tuple(
        LocalDecl(name, t) for name, t in locals.items()), may_interrupt=False)


def two(a: Value, b: Value) -> Value:
    return call(TWO.id, a, b, gives=I32)


STORE_LINE = 7


def analyzed(*functions: FunctionDecl) -> tuple[Program, Analysis]:
    program = Program((Module("lib"), Module("main")), tuple(
        number(fn, lambda n: STORE_LINE if isinstance(n, Store) else None)
        if fn.native is None else fn for fn in (*LIBRARY, *functions)), (), (),
        (GlobalDecl(G, I32), GlobalDecl(H, I32)), "main")
    assert check(program) == ()
    return program, analyze(program)
