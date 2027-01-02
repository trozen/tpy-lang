"""Functions that use declarations as they are read from a program: what the
compiler accepts has a form that passes the checker."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest

from compiled import program, read
from tpy_thir import (
    Borrowed, Call, ClassType, Copy, Elements, ExprStmt, Field, Fixed, FixedInt, FuncId,
    FunctionDecl, Literal, Local, LocalDecl, Move, ParamDecl, ParamKind, Pointee, Program, Ref,
    Return, Stmt, Store, Type, TypeParam, TypeVar, Typing, Unit, Value, check, index_of, to_text,
)
from tpy_thir import Read as ReadPlace

PROGRAM = Path(__file__).parent / "who_hands_over" / "main.py"
I32, UNIT = FixedInt(32), Unit()
T, U, I = TypeVar("T"), TypeVar("U"), TypeVar("I")


class Declared:
    """What the program declares, by the names that its text gives it."""

    def __init__(self, p: Program) -> None:
        self.program, self.typing = p, Typing(index_of(p), None)
        self.classes = {to_text(c.id, p): c.id for c in (*p.classes, *p.protocols)}
        self.functions = {to_text(f.id, p): f.id for f in p.functions}

    def __call__(self, name: str, *args: Type) -> ClassType:
        return ClassType(self.classes[name], args)

    def call(self, name: str, *args: Value, types: tuple[Type, ...] = (),
             elements: Elements | None = None, new: bool = False,
             gives: Type | None = None) -> Call:
        """`elements`: of the first argument. `gives`: where it is not what the
        function declares."""
        c = Call(Fixed(self.functions[name], new), types, args, UNIT,
                 ((0, elements),) if elements is not None else ())
        gives = gives or self.typing.declared(c)
        assert gives is not None
        return replace(c, type=gives)


def f(params: dict[str, Type], result: Type, *body: Stmt, types: tuple[TypeParam, ...] = (),
      locals: dict[str, Type] | None = None, owned: bool = False) -> FunctionDecl:
    return FunctionDecl(
        FuncId("__main__", None, "f"), tuple(ParamDecl(n, t, owned) for n, t in params.items()),
        result, body, type_params=types,
        locals=tuple(LocalDecl(n, t) for n, t in (locals or {}).items()), may_interrupt=False)


def get(name: str) -> ReadPlace:
    return ReadPlace(Local(name))


def let(name: str, v: Value) -> Store:
    return Store(Local(name), v)


def set_field(of: Value, name: str, v: Value) -> Store:
    return Store(Field(Pointee(of), name), v)


def num(n: int) -> Literal:
    return Literal(n, I32)


VALUE = (TypeParam("T", ParamKind.VALUE),)


def of_p(d: Declared) -> tuple[TypeParam, ...]:
    return (TypeParam("I", bound=d("Iterable", d("P"))),)


ACCEPTED: dict[str, Callable[[Declared], FunctionDecl]] = {
    "a view is read again and again": lambda d: f(
        {"s": d("Span", d("Only"))}, I32,
        let("t", get("s")), let("u", get("s")),
        ExprStmt(d.call("two_views", get("t"))), Return(d.call("two_views", get("s"))),
        locals={"t": d("Span", d("Only")), "u": d("Span", d("Only"))}),
    "so are the keys of a dict": lambda d: f(
        {"k": d("dict_keys", I32, d("Only"))}, d("dict_keys", I32, d("Only")),
        let("a", get("k")), let("b", get("k")), Return(get("a")),
        locals={n: d("dict_keys", I32, d("Only")) for n in "ab"}),
    "a list of views is copied": lambda d: f(
        {"xs": Ref(d("list", d("Span", d("Only"))))}, d("list", d("Span", d("Only"))),
        Return(Copy(get("xs")))),
    "a value of a protocol below ValueType": lambda d: f(
        {"x": T, "n": I32}, T,
        ExprStmt(d.call("of_sub_value", get("x"), get("n"), types=(T,))),
        Return(d.call("of_value", get("x"), types=(T,))), types=VALUE),
    "a value of such a protocol is kept": lambda d: f(
        {"x": T}, T, let("y", d.call("lowest", get("x"), types=(T,), gives=T)), Return(get("y")),
        types=VALUE, locals={"y": T}),
    "an object of a class that has such a protocol is lent": lambda d: f(
        {"p": Ref(d("P"))}, Ref(d("P")),
        let("q", d.call("lowest", get("p"), types=(d("P"),))), set_field(get("q"), "n", num(9)),
        Return(get("q")), locals={"q": Ref(d("P"))}),
    "the T of a class, declared again by a method": lambda d: f(
        {"c": Ref(d("Cell", T)), "v": T}, d.typing.index.functions[d.functions["Cell.put"]].result,
        set_field(get("c"), "v", get("v")),
        Return(d.call("Cell.put", get("c"), get("v"), types=(T,))), types=VALUE),
    "an object of a bound that is another T": lambda d: f(
        {"x": Borrowed(T), "y": Borrowed(U)}, UNIT,
        ExprStmt(d.call("of_object", get("y"), types=(U,))),
        ExprStmt(d.call("of_another", get("x"), get("y"), types=(T, U))),
        types=(TypeParam("T", ParamKind.OBJECT), TypeParam("U", ParamKind.OBJECT))),
    "elements are given on": lambda d: f(
        {"xs": d("list", d("P"))}, UNIT,
        ExprStmt(d.call("forward", Move(Local("xs")), types=(d("list", d("P")),),
                        elements=Elements.NOTHING)), owned=True),
    "elements of a T are given on": lambda d: f(
        {"xs": I}, UNIT,
        ExprStmt(d.call("take", Move(Local("xs")), types=(I,), elements=Elements.NOTHING)),
        types=of_p(d)),
    "only the step without an argument counts": lambda d: f(
        {"c": Ref(d("Cursor")), "o": Ref(d("Over"))}, UNIT,
        *(ExprStmt(d.call("take", get(n), types=(Ref(d(c)),), elements=Elements.NOTHING))
          for n, c in (("c", "Cursor"), ("o", "Over")))),
    "what a protocol without steps takes over": lambda d: f(
        {"s": Ref(d("Lends"))}, UNIT,
        ExprStmt(d.call("use_sink", get("s"), types=(d("Lends"),)))),
    "a readonly object is lent as a T of its own": lambda d: f(
        {"s": Ref(d("Lends"), True)}, UNIT,
        ExprStmt(d.call("use_sink", get("s"), types=(Ref(d("Lends"), True),)))),
    "a new list from elements that are given on": lambda d: f(
        {"xs": I}, d("list", d("P")),
        Return(d.call("list.__init__(I)", Move(Local("xs")), types=(d("P"), I),
                      elements=Elements.NOTHING, new=True)), types=of_p(d)),
    "what is lent is written through": lambda d: f(
        {"p": Ref(d("P"))}, UNIT, set_field(d.call("P.me(&P)", get("p")), "n", num(8))),
}

REFUSED: dict[str, tuple[str, Callable[[Declared], FunctionDecl]]] = {
    "a view that is copied": ("copy", lambda d: f(
        {"s": Ref(d("Span", d("Only")))}, d("Span", d("Only")), Return(Copy(get("s"))))),
    "a class that owns what cannot be copied": ("copy", lambda d: f(
        {"t": Ref(d("TreeOfOnly"))}, d("TreeOfOnly"), Return(Copy(get("t"))))),
    "an object is no value": ("type arguments", lambda d: f(
        {"p": Ref(d("P"))}, UNIT,
        ExprStmt(d.call("of_value", Copy(get("p")), types=(d("P"),))))),
    "a readonly object for a T of a protocol below ValueType": ("argument type", lambda d: f(
        {"p": Ref(d("P"), True)}, Ref(d("P"), True),
        Return(d.call("lowest", get("p"), types=(d("P"),))))),
    "nothing is said of the elements": ("handed over", lambda d: f(
        {"o": Ref(d("Over"))}, UNIT,
        ExprStmt(d.call("take", get("o"), types=(Ref(d("Over")),))))),
    "elements that nobody wants": ("handed over", lambda d: f(
        {"s": Ref(d("Lends"))}, UNIT,
        ExprStmt(d.call("use_sink", get("s"), types=(d("Lends"),), elements=Elements.COPIED)))),
    "a readonly object is written through": ("readonly", lambda d: f(
        {"p": Ref(d("P"), True)}, UNIT,
        set_field(d.call("P.me(&readonly P)", get("p")), "n", num(8)))),
    "a readonly object for one that may change": ("argument type", lambda d: f(
        {"p": Ref(d("P"), True)}, Ref(d("P")), Return(d.call("P.me(&P)", get("p"))))),
    "a readonly list to make a list from": ("readonly", lambda d: f(
        {"xs": Ref(d("list", d("P")), True)}, d("list", d("P")),
        Return(d.call("list.__init__(I)", get("xs"),
                      types=(d("P"), Ref(d("list", d("P")), True)),
                      elements=Elements.COPIED, new=True)))),
}


@pytest.fixture(scope="module")
def declared() -> Declared:
    return Declared(program(read(PROGRAM).declarations))


def rules(d: Declared, fn: FunctionDecl) -> list[str]:
    p = d.program
    return [x.rule for x in check(replace(p, functions=(*p.functions, fn)))]


@pytest.mark.parametrize("name", ACCEPTED)
def test_passes(declared: Declared, name: str) -> None:
    assert rules(declared, ACCEPTED[name](declared)) == []


@pytest.mark.parametrize("name", REFUSED)
def test_is_refused(declared: Declared, name: str) -> None:
    rule, fn = REFUSED[name]
    assert rules(declared, fn(declared)) == [rule]
