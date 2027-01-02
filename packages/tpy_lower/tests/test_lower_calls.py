"""Calls with every kind of parameter, given something mutable and something
readonly: what the compiler accepts passes the checker, and what it refuses for
being readonly does not, whatever `T` it may have found."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, replace

import pytest

import refused_calls
import shapes
from compiled import compiled, program
from tpy_lower import declarations
from tpy_thir import (
    Call, ClassId, ClassType, Copy, Elements, ExprStmt, Fixed, FuncId, FunctionDecl, FunctionKind,
    Index, Local, ParamDecl, Program, Read, Ref, Type, Typing, Unit, check, number,
)
from tpyc.parse.nodes import TpyCall, TpyExprStmt
from tpyc.typesys import ReadonlyType

REFUSED = refused_calls.recorded()
LIST, SPAN = ClassId("builtins", "list"), ClassId("tpy", "Span")


def of_user(name: str, *args: Type) -> ClassType:
    return ClassType(ClassId("__main__", name), args)


@dataclass(frozen=True)
class Calls:
    """`readonly`: whether the compiler put something readonly in for `T`, for
    the functions where it finds that out."""
    program: Program
    functions: dict[str, FunctionDecl]
    readonly: dict[str, bool]
    index: Index


@pytest.fixture(scope="module")
def calls(tmp_path_factory: pytest.TempPathFactory) -> Calls:
    """All that is accepted, in one program."""
    path = tmp_path_factory.mktemp("calls") / "main.py"
    accepted = [g for g in shapes.calls() if g.name not in REFUSED]
    path.write_text(shapes.calling_source(accepted))
    with compiled(path) as modules:
        [entry] = [m for m in modules if m.is_entry_point]
        readonly = {}
        for f in entry.ast.functions:
            s = f.body[0]
            if isinstance(s, TpyExprStmt) and isinstance(s.expr, TpyCall) \
                    and s.expr.inferred_type_args:
                readonly[f.name] = isinstance(s.expr.inferred_type_args[-1], ReadonlyType)
        p = program(declarations(modules))
    functions = {(f.id.owner or "C_" + f.id.name).removeprefix("C_"): f for f in p.functions
                 if f.id.module == "__main__" and (f.id.name in ("m", "__init__")
                                                   or f.id.owner is None)
                 and not (f.id.name == "__init__" and "__constructor" not in f.id.owner)}
    return Calls(p, functions, readonly, Index(p))


def given_type(g: shapes.Given) -> Type:
    t = of_user(g.stands_for)
    form = g.cell.form
    of = {"box": of_user("Box", t), "span": ClassType(SPAN, (t,)), "uses_own": of_user("User")}
    whole = t if form in ("bare", "readonly", "own") else of.get(form, ClassType(LIST, (t,)))
    return whole if whole in (of_user("Number"), of["span"]) else Ref(whole, g.readonly)


def written(calls: Calls, g: shapes.Given, f: FunctionDecl, t: Type) -> FunctionDecl:
    """The function that has the call, with `t` for `T`."""
    plain, a = of_user(g.stands_for), given_type(g)
    given = {"a": a, "s": plain if g.stands_for == "Number" else Ref(plain)}
    if f.kind is FunctionKind.METHOD:
        given = {"c": Ref(ClassType(ClassId("__main__", f.id.owner or ""), (plain,))), **given}
    # A made up type parameter stands for what the parameter is given, lent or not.
    x = next(p for p in f.params if p.name == "x")
    callee = Typing(calls.index, f)
    whole = callee.given_whole(x) is not None
    types = {"T": t, "S": plain}
    type_args = tuple(types.get(p.name, a if whole or not isinstance(a, Ref) else a.target)
                      for p in f.type_params)
    args = []
    new = f.kind is FunctionKind.INIT
    passed = f.params[new:]
    for name, p in zip(given, passed):
        value = Read(Local(name))
        taken = p.owned and isinstance(given[name], Ref) and not isinstance(t, Ref)
        args.append(Copy(value) if taken else value)
    wants = [k for k, p in enumerate(passed) if callee.wants_elements(p)]
    verdict = Elements.NOTHING if g.stands_for == "Number" else Elements.COPIED
    result = ClassType(ClassId("__main__", f.id.owner or ""), (t,)) if new else Unit()
    call = Call(Fixed(f.id, new=new), type_args, tuple(args), result,
                elements=tuple((k, verdict) for k in wants))
    params = tuple(ParamDecl(n, x) for n, x in given.items() if n != "s" or "S" in types_of(g))
    return number(FunctionDecl(FuncId("__main__", None, f"in_thir_{g.name}"), params, Unit(),
                               (ExprStmt(call),), may_interrupt=False))


def types_of(g: shapes.Given) -> str:
    return "S" if g.cell.kind.startswith(("as_", "own_")) else ""


def problems(calls: Calls, fs: list[FunctionDecl]) -> list[list[str]]:
    found = check(replace(calls.program, functions=(*calls.program.functions, *fs)))
    ids = {f.id for f in fs}
    assert [p for p in found if p.function not in ids][:3] == []
    return [[f"{p.rule}: {p.text}" for p in found if p.function == f.id] for f in fs]


def split(calls: Calls, accepted: bool) -> Iterator[tuple[shapes.Given, FunctionDecl]]:
    for g in shapes.calls():
        if (g.name not in REFUSED) == accepted and g.cell.name in calls.functions:
            yield g, calls.functions[g.cell.name]


def test_what_is_accepted_passes(calls: Calls) -> None:
    given = list(split(calls, True))
    fs = []
    for g, f in given:
        plain = of_user(g.stands_for)
        fs.append(written(calls, g, f, Ref(plain, True)
                          if calls.readonly.get(g.name) and g.stands_for == "Object" else plain))
    assert {g.name: x for (g, _), x in zip(given, problems(calls, fs)) if x} == {}
    assert len(given) == 893


def test_what_is_refused_for_being_readonly_is_refused(calls: Calls) -> None:
    given = [(g, f) for g, f in split(calls, False) if "as mutable" in REFUSED[g.name]]
    for readonly in (False, True):
        fs = {}
        for g, f in given:
            t = of_user(g.stands_for)
            # Only for a function the compiler may find a readonly `T`.
            if not readonly or g.stands_for == "Object" and "function" in g.cell.owner:
                fs[g.name] = written(calls, g, f, Ref(t, True) if readonly else t)
        rules = {n: {p.split(":")[0] for p in found}
                 for n, found in zip(fs, problems(calls, list(fs.values())))}
        assert {n: r for n, r in rules.items() if not r & {"argument type", "readonly"}} == {}
    assert len(given) == 199


def test_the_recorded_answers_are_the_compilers() -> None:
    """One call of every kind of answer; that nothing else is refused shows in
    the program with all the others."""
    kinds: dict[str, shapes.Given] = {}
    for g in shapes.calls():
        if g.name in REFUSED:
            kinds.setdefault(REFUSED[g.name].replace(g.cell.name, ""), g)
    assert 10 < len(kinds) < 40
    assert {g.name: refused_calls.error(g) for g in kinds.values()} == {
        g.name: REFUSED[g.name] for g in kinds.values()}
