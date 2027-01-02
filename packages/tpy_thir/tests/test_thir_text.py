"""The text form: what people see, and that it leaves nothing out."""

from __future__ import annotations

import ast
import math
import struct
import types
import typing
from collections.abc import Callable, Iterator, Mapping
from collections.abc import Set as AbstractSet
from dataclasses import fields, is_dataclass, replace
from enum import Enum
from random import Random
from typing import Any

import pytest
from counting import work
from one_change import Values, parts, same_text
from random_programs import random_program
from thir_samples import (
    AREA, BOOL, I32, ITEM, LIST_FROM, LIST_ITER_OWNED, LOOPS, NEXT_VALUE, P, SAMPLES, SHOW, STR, T,
    UNIT,
    array_of, call, func, init_of, library, list_of, main, num, op, params, program, read, sample,
    text,
)

import tpy_thir
from tpy_thir import (
    SELF, Argument, BigInt, Binding, BindingKind, Block, Borrow, Borrowed, Break, BuiltinDecl,
    Change, ClassDecl, ClassId, ClassType, Construct, Copy, Effects, Element, Elements, ExprStmt,
    Field, FieldDecl, Fixed, FixedInt, Float, FuncId, FunctionDecl, FunctionKind, Global,
    GlobalDecl, If, Literal, Local, LocalDecl, LocalKind, Module, NativeClass, NativeFunction,
    ParamDecl, ParamKind, Path, Move, Pointee, Problem, Program, ProtocolDecl, Read, Ref, Return,
    Stmt, Store, Str, Type, TypeParam, TypeVar, Value, While, check, number, quote, to_text, walk,
)

EXPECTED = {
    "numbers": """\
fn area(w: i32, h: i32) -> i32
  if lt(read w, 0:i32):bool { return 0:i32 }
  return add[overflow](mul[overflow](read w, read h):i32, 1:i32):i32
""",
    "changed text": """\
fn f(r: &R) -> unit
  expr call show(read (*r).name, call rename(read r))
  expr call renamed(read r, read (*r).name)
""",
    "save places": """\
fn f(ready: bool) -> unit
  locals r: R, z: P
  r = call new R("old":str)
  z = call mk(read r.name, call rename(borrow r))
  if and(read ready, call pick(read r.name, call rename(borrow r))) { expr call use("one":str) }
  else if call pick(read r.name, call rename(borrow r)) { expr call use("two":str) }
""",
    "order": """\
fn f(i: i32) -> unit
  locals xs: list[i32], ys: list[i32], a: i32, b: i32, zs: Array[i32,2]
  xs = call new list.__init__()[i32]()
  ys = call new list.__init__()[i32]()
  a = add[overflow](call list.__getitem__(i32)[i32](borrow xs, read i), \
call list.__getitem__(i32)[i32](borrow ys, read i)):i32
  b = add[overflow](call say("one":str, 1:i32), call say("two":str, 2:i32)):i32
  zs = construct Array[i32,2](call say("a":str, 1:i32), \
sub[overflow](call say("b":str, 2:i32), call say("c":str, 3:i32)):i32)
""",
    "contains": """\
fn f() -> unit
  locals c: bool, _v: i32, _l: list[i32]
  c = block {
    _v = call say("in":str, 9:i32)
    _l = call lits(1:i32)
    => call list.__contains__[T=i32, U=i32](borrow _l, read _v)
  }
""",
    "loops": """\
fn f(k: i32, t: i32) -> unit
  locals names: list[str], out: list[i32], n: str, i: i32
  names = call new list.__init__()[str]()
  out = call new list.__init__()[i32]()
  foreach n in walk direct borrow names \
by list.__iter__[T](&readonly list[T])[str], Iterator.__next__[str] takes str
    expr call list.append[i32](borrow out, 1:i32)
    expr call use(read n)
  foreach i count 0:i32 .. read k step 1:i32
    t = add[overflow](read t, mul[overflow](read i, read i):i32):i32
""",
    "lists": """\
fn f() -> unit
  locals xs: list[Item]
  xs = call new list.__init__(I)[T=Item, I=Array[Item,2]]\
(elements nothing construct Array[Item,2](call new Item(1:i32), call new Item(2:i32)))
  expr call list.append[Item](borrow xs, call new Item(3:i32))
  expr call Item.bump(call list.__getitem__(i32)[Item](borrow xs, 0:i32), 5:i32)
""",
    "rebind": """\
fn f() -> unit
  locals q: &P, r: &P, _o1: P, _o2: P
  _o1 = call new P(1:i32)
  q = borrow _o1
  r = read q
  _o2 = call new P(2:i32)
  q = borrow _o2
  (*r).n = 5:i32
""",
    "print": """\
fn f() -> unit
  locals _p0: i32, _p1: i32, _h: P, p: P
  expr block {
    _p0 = call say("c":str, 1:i32)
    _p1 = call say("d":str, 2:i32)
    expr call show("first":str, read _p0)
    expr call show("second":str, read _p1)
    expr call use(choose(lt(read _p0, read _p1):bool, "up":str, "down":str))
    => None:unit
  }
  expr block { _h = call new P(4:i32); => call take(borrow _h) }
  p = call new P(7:i32)
  expr call keep(copy borrow p)
  expr call keep(move p)
""",
}


VALUES = Values(random_program(seed) for seed in range(60))


# That is told of a `__del__` only, see below.
LEFT_OUT = (FunctionDecl, "may_interrupt")


def assert_says_all(p: Program) -> None:
    """The text leaves nothing of `p` out: another value anywhere gives another text."""
    r = Random(0)
    every = [x for x in parts(p) if x.holder != LEFT_OUT]
    changed, bad = same_text(r.sample(every, min(60, len(every))), VALUES, r, to_text)
    assert changed and not bad


def numbered(p: Program) -> Program:
    return replace(p, functions=tuple(number(f) for f in p.functions))


@pytest.mark.parametrize("name", SAMPLES)
def test_sample_looks_like_this(name: str) -> None:
    assert to_text(SAMPLES[name], sample(name)) == EXPECTED[name]


@pytest.mark.parametrize("name", SAMPLES)
def test_sample_says_all(name: str) -> None:
    assert_says_all(sample(name))
    assert_says_all(numbered(sample(name)))


def test_numbers_are_shown() -> None:
    p = numbered(sample("changed text"))
    assert to_text(p.functions[-1], p) == """\
fn f(r: &R) -> unit
  #5 expr #4 call show(#1 read (*#0 r).name, #3 call rename(#2 read r))
  #10 expr #9 call renamed(#6 read r, #8 read (*#7 r).name)
"""


def test_number_of_a_followed_reference_is_shown() -> None:
    p = numbered(sample("rebind"))
    assert "  #14 (*#13 r).n = #12 5:i32\n" in to_text(p.functions[-1], p)


def drawn(x: object) -> Iterator[tuple[type, str, object]]:
    """(class, field, what was seen in it) of everything inside `x`."""
    if isinstance(x, (tuple, AbstractSet)):
        for e in x:
            yield from drawn(e)
    elif isinstance(x, Mapping):
        yield from drawn(tuple(x.values()))
    elif is_dataclass(x) and not isinstance(x, type):
        for f in fields(x):
            v = getattr(x, f.name)
            yield type(x), f.name, (
                v if v is None or isinstance(v, (bool, Enum)) else
                (type(v), bool(v)) if isinstance(v, (tuple, AbstractSet, Mapping)) else type(v))
            yield from drawn(v)


def possible(hint: Any) -> Iterator[object]:
    """What `drawn` can see where a field is declared so."""
    origin = typing.get_origin(hint)
    if origin in (typing.Union, types.UnionType):
        for h in typing.get_args(hint):
            yield from possible(h)
    elif hint is bool:
        yield from (True, False)
    elif hint is types.NoneType:
        yield None
    elif isinstance(hint, type) and issubclass(hint, Enum):
        yield from hint
    elif origin in (tuple, frozenset, Mapping):
        kind = dict if origin is Mapping else origin
        yield from ((kind, True), (kind, False))
    elif hint in (int, str, float, bytes):
        yield hint


def test_every_field_is_said() -> None:
    r = Random(0)
    for holder, there in VALUES.parts.items():
        if holder == LEFT_OUT:
            continue
        changed, bad = same_text(r.sample(there, min(40, len(there))), VALUES, r, to_text)
        assert changed and not bad, holder


def test_only_a_del_says_that_it_may_be_interrupted() -> None:
    me = (ParamDecl("self", Ref(ClassType(P))),)
    for name, yes, line in (("__del__", True, "  may_interrupt\n"), ("__del__", False, ""),
                            ("close", True, "")):
        fn = FunctionDecl(FuncId("main", "P", name), me, UNIT, (), FunctionKind.METHOD,
                          may_interrupt=yes)
        assert to_text(fn, program(fn)) == f"fn P.{name}(self: &P) -> unit\n{line}"


def test_random_programs_have_everything() -> None:
    """Every node, type and declaration, in every form that a field can have."""
    seen: set[object] = set()
    for seed in range(400):
        p = random_program(seed)
        assert to_text(p)
        seen |= set(drawn(p))
    kinds = {k for n in tpy_thir.__all__ if isinstance(k := getattr(tpy_thir, n), type)
             and is_dataclass(k)}
    # What a program is not made of, what only its subclasses are, and a file
    # without any function.
    kinds -= {Problem, tpy_thir.Node, tpy_thir.Place, Value, Stmt, Type}
    unused = {(Program, n, (tuple, False)) for n in ("modules", "functions", "globals")}
    due: set[object] = {(k, f, v) for k in kinds
                        for f, hint in typing.get_type_hints(k).items() for v in possible(hint)}
    assert due - seen == unused
    assert {k for k in kinds if fields(k)} == {k for k, _, _ in seen}  # type: ignore[misc]


# Words of the text form, names of types, and letters outside ASCII, one of
# them written with a mark of its own.
ODD = ("read", "move", "copy", "call", "new", "convert", "checked",
       "func", "block", "add", "if", "else", "while", "foreach", "walk", "count", "by",
       "step", "clear", "expr", "return", "break", "module", "class", "global", "fn", "declare",
       "runs", "home", "field", "init", "method", "bind", "text", "value", "kind", "effects",
       "known", "reads", "output", "noalloc",
       "locals", "lines", "hidden", "named", "flag", "native", "protocol", "extends", "final",
       "owned", "elements", "carries_ref", "fixed_array", "like", "copyable", "object", "number",
       "Self", "any", "result", "readonly", "borrowed",
       "i32", "u8", "f64", "str", "int", "bool", "unit", "True", "None", "inf", "nan", "x",
       "\u0928\u092e\u0938\u094d\u0924\u0947", "\u017c\u00f3\u0142w")


def named(n: str) -> Program:
    """A program in which everything has the name `n`."""
    here, there = ClassId(n, n), ClassId(f"{n}.{n}", n)
    t, of_i32 = ClassType(here, (TypeVar(n),)), ClassType(here, (I32,))
    me = ParamDecl("self", Ref(t))
    new, method = FuncId(n, n, "__init__"), FuncId(n, n, n)
    g, count = Global(n, None, n), Global(n, n, n)
    f, code = FuncId(n, None, n), FuncId(n, None, "code")
    held = Global(n, None, f"held_{n}")
    at = Path(2, (Element(Argument(0)), n))
    p, x = ParamDecl(n, Ref(of_i32)), LocalDecl(f"_{n}", I32, LocalKind.HIDDEN)
    return Program(
        (Module(f"{n}.{n}"), Module(n, code)),
        (FunctionDecl(new, (me, ParamDecl(n, TypeVar(n))), UNIT, (
            Store(Field(Pointee(read("self")), n), Move(Local(n))),),
            FunctionKind.INIT, params(n), may_interrupt=False),
         FunctionDecl(method, (me,), TypeVar(n), NativeFunction(
             Effects(reads=frozenset({Path(count)}))), FunctionKind.METHOD, params(n),
                      may_interrupt=False),
         FunctionDecl(f, (p, ParamDecl("other", I32)), I32, (
             Store(Local(f"_{n}"), Read(Field(Pointee(read(n)), n))),
             Store(g, read(f"_{n}")),
             While(op("lt", Read(g), Read(count), type=BOOL), (Break(),)),
             ExprStmt(call(f, Borrow(Pointee(read(n))), num(1), gives=I32)),
             ExprStmt(call(new, num(1), types=(I32,), gives=of_i32, new=True)),
             Return(call(method, read(n), types=(I32,), gives=I32))), locals=(x,),
                      may_interrupt=False),
         FunctionDecl(code, (), UNIT, (), may_interrupt=False),
         FunctionDecl(FuncId(n, None, "effect"),
                      (ParamDecl(n, I32), ParamDecl("other", Ref(of_i32)),
                       ParamDecl("many", Ref(ClassType(here, (of_i32,))))), UNIT,
                      NativeFunction(Effects(
                          True, reads=frozenset({at, Path(held, (n,)), Path(0)}),
                          keeps=frozenset({(at, tpy_thir.AnyPath(here, n))}))),
                      may_interrupt=False),
         FunctionDecl(FuncId(n, None, "bound"), (ParamDecl(n, TypeVar("B")),), UNIT, (),
                      type_params=(*params(n), TypeParam(
                          "B", bound=ClassType(there, (TypeVar(n),)))), may_interrupt=False),
         FunctionDecl(FuncId(there.module, n, n), (ParamDecl("self", Ref(SELF)),), I32, None,
                      FunctionKind.METHOD, params("T"), may_interrupt=False)),
        (ClassDecl(here, params(n), (FieldDecl(n, TypeVar(n)),), home=f"{n}.{n}"),),
        (ProtocolDecl(there, params("T")),),
        (GlobalDecl(g, I32), GlobalDecl(count, I32, True, {n: Binding(BindingKind.FUNCTION, n)}),
         GlobalDecl(held, of_i32)), n)


@pytest.mark.parametrize("n", ODD)
def test_any_name_is_told_apart(n: str) -> None:
    p = named(n)
    assert check(p) == ()
    assert_says_all(p)
    assert_says_all(numbered(p))


def test_type_parameter_named_like_a_type() -> None:
    of_type, of_param = (FunctionDecl(FuncId("main", None, "f"), (), t, None, FunctionKind.FUNCTION,
                                      params("i32"), may_interrupt=False)
                         for t in (I32, TypeVar("i32")))
    assert "declare f[i32]() -> i32\n" in to_text(program(of_type))
    assert "declare f[i32]() -> $i32\n" in to_text(program(of_param))
    for f in (of_type, of_param):
        assert_says_all(program(f))


@pytest.mark.parametrize("module", ["new", "checked"])
def test_module_called_like_a_word_before_a_call(module: str) -> None:
    """Only the colons tell `f` of module `m.a` from `a.f` of module `m`, when
    others are called `f` and `a.f`."""
    ids = (FuncId(f"{module}.a", None, "f"), FuncId(module, "a", "f"), FuncId("main", "a", "f"))
    p = Program((Module(module), Module(f"{module}.a"), Module("main")),
                (*(FunctionDecl(i, (), I32, None, may_interrupt=False) for i in ids),
                 main(*(ExprStmt(call(i, gives=I32)) for i in ids))),
                tuple(ClassDecl(ClassId(m, "a"), (), NativeClass()) for m in (module, "main")), (),
                (), "main")
    assert check(p) == ()
    assert f"expr call {module}::a.f#0()" in to_text(p)
    assert_says_all(p)


def test_functions_told_apart_by_what_they_declare() -> None:
    """By their parameters; then by their type parameters and `self`; by their
    number where that is all the same."""
    t, own = params("T"), Ref(ClassType(P))
    looks = ClassType(ClassId("tpy", "Equatable"))
    fs = [
        FunctionDecl(FuncId("main", None, "h", k), tuple(ParamDecl(f"p{n}", x, owned)
                                                         for n, (x, owned) in enumerate(ps)),
                     UNIT, None, FunctionKind.FUNCTION, tps, may_interrupt=False)
        for k, (tps, ps) in enumerate((
            (t, ()), (t, ((I32, False),)), (t, ((I32, False), (STR, False))), (t, ((T, False),)),
            (t, ((T, True),)), (t, ((own, False),)), (params(T=looks), ((T, False),)),
            (params(T="value"), ((T, False),)), (t, ((own, False),)),
            (t, ((array_of(I32, 3), True),))))]
    p = program(*fs, main(*(
        ExprStmt(call(f.id, *[num(1)] * len(f.params), types=(I32,), gives=UNIT)) for f in fs)))
    assert [to_text(f.id, p) for f in fs] == [
        "h()", "h(i32)", "h(i32, str)", "h[T](T)", "h(owned T)", "h#5", "h[T: Equatable](T)",
        "h[T: value](T)", "h#8", "h(owned Array[i32,3])"]
    assert_says_all(p)


def test_not_a_number() -> None:
    """`==` tells none from another, and the sign and the payload do reach the
    output."""
    texts = {0x7ff8 << 48: "nan", 0xfff8 << 48: "nan(0xfff8000000000000)",
             0x7ff8000000000001: "nan(0x7ff8000000000001)"}
    literals = []
    for bits, shown in texts.items():
        v = Literal(struct.unpack("<d", struct.pack("<Q", bits))[0], Float())
        p = program(main(Return(v), result=Float()))
        assert check(p) == ()
        assert_says_all(p)
        assert f"return {shown}:f64\n" in to_text(p)
        literals.append(v)
    assert len(set(literals)) == 3


def test_constants_that_python_takes_for_equal() -> None:
    values = (0, 0.0, -0.0, False, 1, 1.0, True, math.nan)
    literals = [Literal(v, I32) for v in values]
    assert len(set(literals)) == len(values)
    assert [a == b for a in literals for b in literals].count(True) == len(values)
    assert Literal(1, I32) != Literal(1, BigInt()) and Literal(1, I32) != 1


# ------------------------------------------------------------------- size

def statements(n: int) -> FunctionDecl:
    return main(*[Store(Local(f"x{k}"), num(k)) for k in range(n)],
                locals=tuple(LocalDecl(f"x{k}", I32) for k in range(n)))


def nested_blocks(n: int) -> FunctionDecl:
    v: Value = text("a" * 120)
    for _ in range(n):
        v = Block((ExprStmt(num(1)),), v)
    return main(ExprStmt(v))


def nested_ifs(n: int) -> FunctionDecl:
    s: Stmt = ExprStmt(text("a" * 120))
    for _ in range(n):
        s = ExprStmt(Block((If(Literal(True, BOOL), (s,)),), num(1)))
    return main(s)


def followed_references(n: int) -> FunctionDecl:
    v: Value = read("p")
    for _ in range(n):
        v = Borrow(Pointee(v))
    return main(ExprStmt(v), params=(("p", Ref(ClassType(P))),))


def wide_class(n: int) -> Program:
    c = ClassId("main", "Wide")
    init = init_of(c, *((f"n{k}", I32) for k in range(n)))
    decl = ClassDecl(c, (), tuple(FieldDecl(f"n{k}", I32) for k in range(n)), copyable=())
    make = Construct(ClassType(c), tuple(num(k) for k in range(n)))
    return program(init, main(ExprStmt(make)), classes=(decl,))


def overloads(n: int) -> Program:
    ids = [FuncId("main", None, "g") for k in range(n)]
    return program(*(FunctionDecl(i, (ParamDecl("a", I32),), UNIT, None,
                                  may_interrupt=False) for i in ids),
                   main(*(ExprStmt(call(i, num(1), gives=UNIT)) for i in ids)))


def copies(n: int) -> Program:
    """`n` copies of an object that holds `n` lists."""
    c = ClassId("main", "Lists")
    fields_ = tuple(FieldDecl(f"n{k}", ClassType(ClassId("builtins", "list"), (I32,)))
                    for k in range(n))
    me = ParamDecl("self", Ref(ClassType(c)))
    init = FunctionDecl(FuncId("main", "Lists", "__init__"), (me,), UNIT, None, FunctionKind.INIT,
                        may_interrupt=False)
    held = FunctionDecl(FuncId("main", None, "held"), (), Ref(ClassType(c)), None,
                        may_interrupt=False)
    return program(init, held, main(*[ExprStmt(Copy(call(held.id, gives=held.result)))] * n),
                   classes=(ClassDecl(c, (), fields_, copyable=()),))


def classes(n: int) -> Program:
    """Each class holds an object of the next, and all of them are copied."""
    ids = [ClassId("main", f"C{k}") for k in range(n)]
    decls = [ClassDecl(a, (), (FieldDecl("held", ClassType(b)),), copyable=())
             for a, b in zip(ids, ids[1:])]
    inits = [FunctionDecl(FuncId("main", c.name, "__init__"),
                          (ParamDecl("self", Ref(ClassType(c))),), UNIT, None, FunctionKind.INIT,
                          may_interrupt=False)
             for c in ids]
    makers = [FunctionDecl(FuncId("main", None, f"held{k}"), (), Ref(ClassType(c)), None,
                           may_interrupt=False)
              for k, c in enumerate(ids)]
    return program(*inits, *makers,
                   main(*(ExprStmt(Copy(call(m.id, gives=m.result))) for m in makers)),
                   classes=(*decls, ClassDecl(ids[-1], (), (), copyable=())))


SIZES: dict[str, tuple[Callable[[int], Program], int]] = {
    "statements": (lambda n: program(statements(n)), 200),
    "nested blocks": (lambda n: program(nested_blocks(n)), 20),
    "nested ifs": (lambda n: program(nested_ifs(n)), 14),
    "followed references": (lambda n: program(followed_references(n)), 40),
    "fields": (wide_class, 200),
    "overloads": (overloads, 200),
    "copies": (copies, 60),
    "classes": (classes, 60),
}


@pytest.mark.parametrize("name", SIZES)
def test_work_grows_with_the_size(name: str) -> None:
    make, n = SIZES[name]
    whats: tuple[Callable[[Program], object], ...] = (to_text, check)
    for what in whats:
        library, small, large = (work(lambda p=numbered(p): what(p))
                                 for p in (program(), make(n), make(2 * n)))
        assert 0 < large - library < 2.6 * (small - library), what


def test_lines_are_checked_in_one_go() -> None:
    compared = 0

    class Number(int):
        def __eq__(self, other: object) -> bool:
            nonlocal compared
            compared += 1
            return int(self) == other

        __hash__ = int.__hash__

    f = number(statements(500))
    f = replace(f, lines={Number(k): 1 for k in range(1000)})
    assert check(program(f)) == ()
    assert compared < 5000


def test_signature_only_where_names_look_the_same() -> None:
    p = sample("loops")
    assert to_text(SHOW.id, p) == "show"
    assert to_text(LIST_FROM, p) == "list.__init__(I)"
    assert to_text(LIST_ITER_OWNED, p) == "list.__iter__[T](owned list[T])"
    assert to_text(NEXT_VALUE, p) == "next(borrowed I, T)"
    assert to_text(FuncId("other", None, "gone"), p) == "other::gone#0"


def test_module_where_two_have_the_name() -> None:
    twin = FunctionDecl(FuncId("tpy", None, "area"), AREA.params, I32, None, may_interrupt=False)
    p = program(twin)
    assert to_text(twin.id, p) == "tpy.area"
    assert [to_text(f.id, p) for f in p.functions if f.id.name == "area"] == ["main.area",
                                                                             "tpy.area"]


def test_every_function_has_its_own_text() -> None:
    for seed in range(100):
        p = random_program(seed)
        ids = [f.id for f in p.functions]
        assert len({to_text(i, p) for i in ids}) == len(ids)


def test_dotted_module_and_nested_class_stay_apart() -> None:
    a, b = FuncId("a.b", None, "f"), FuncId("a", "b", "f")
    p = Program((Module("a"), Module("a.b")),
                tuple(FunctionDecl(i, (), I32, None,
                                   may_interrupt=False) for i in (a, b)), (), (), (), "a")
    assert to_text(a, p) != to_text(b, p)
    assert_says_all(p)


def test_class_named_like_a_type() -> None:
    c = ClassDecl(ClassId("main", "i32"), (), NativeClass())
    p = program(func("g", ("x", Ref(ClassType(c.id))), body=None), classes=(c,))
    assert "declare g(x: &main.i32) -> unit" in to_text(p)
    assert_says_all(p)


def test_wrong_program_can_be_written() -> None:
    f = main(ExprStmt(call(FuncId("main", None, "gone"), read("nobody"), gives=UNIT)),
             Store(Pointee(Read(Local("read"))), num(1)))
    text = to_text(f, program(f))
    assert "expr call main::gone#0(read nobody)" in text
    assert "*read read = 1:i32" in text


def test_what_a_parameter_starts_with() -> None:
    limit = Global("main", None, "LIMIT")
    f = func("f", ("n", I32), ("m", I32), result=I32, body=())
    more = op("add", Read(limit), num(1))
    f = replace(f, params=(f.params[0], replace(f.params[1], default=more)))
    p = replace(program(f), globals=(GlobalDecl(limit, I32, True, value=num(4)),))
    text = to_text(p)
    assert "fn f(n: i32, m: i32 = add(read @LIMIT, 1:i32):i32) -> i32" in text
    assert "global final LIMIT: i32 = 4:i32" in text


def test_small_program() -> None:
    f = func("f", ("x", I32), result=I32, body=())
    f = replace(f, locals=(LocalDecl("y", I32),), body=(
        Store(Local("y"), op("add", read("x"), num(1))),
        While(op("lt", read("y"), num(9), type=BOOL), (Break(),)), Return(read("y"))))
    lines = iter((3, 3, 3, 3, 4, 4, 4, 4, 5, 6, 6))
    g = func("g", body=None)
    g = replace(g, id=replace(g.id, module="lib"))
    p = Program((Module("lib", g.id), Module("main")), (g, number(f, lambda x: next(lines))),
                (ClassDecl(P, (), (FieldDecl("n", I32), FieldDecl("m", I32, num(3))), copyable=()),),
                (), (), "main")
    assert to_text(p) == """\
program main
  module lib runs g
  module main

module main
class P copyable
  field n: i32
  field m: i32 = 3:i32

module lib
declare g() -> unit

module main
fn f(x: i32) -> i32
  locals y: i32
  #3 y = #2 add(#0 read x, #1 1:i32):i32
  #7 while #6 lt(#4 read y, #5 9:i32):bool
    #8 break
  #10 return #9 read y
  lines 0-3: 3, 4-7: 4, 8: 5, 9-10: 6
"""
    assert_says_all(p)


def test_part_of_a_function_alone() -> None:
    p = sample("rebind")
    f = p.functions[-1]
    assert f.body is not None
    last = f.body[-1]
    assert isinstance(last, Store)
    assert to_text(last, p, f) == "(*r).n = 5:i32"
    assert to_text(last.place, p, f) == "(*r).n"
    assert to_text(last.value, p, f) == "5:i32"
    assert to_text(P, p) == "P"


def test_class_that_is_a_text_and_readonly_loans() -> None:
    c = ClassDecl(ClassId("main", "Text"), params("T"), NativeClass(like=Str()))
    f = library(FuncId("main", None, "g"), (ParamDecl("n", T),), Borrowed(T, readonly=True), "x",
                Effects(True, output=True, fails=frozenset()), kind=FunctionKind.FUNCTION)
    p = program(f, classes=(c,))
    assert "class Text[T] native like str\n" in to_text(p)
    assert "native g[T](n: T) -> borrowed readonly T\n  effects known; output\n" in to_text(p)
    assert_says_all(p)


def test_what_a_function_may_take_over() -> None:
    f = library(FuncId("main", None, "g"), (ParamDecl("a", Str()), ParamDecl("b", Str())), Str(),
                "x", kind=FunctionKind.FUNCTION)
    assert isinstance(f.body, NativeFunction)
    p = program(replace(f, body=replace(f.body, adopts=frozenset({1, 0}))))
    assert "native g[T](a: str, b: str) -> str\n  adopts a, b\n  bind" in to_text(p)


def test_binding_of_a_global() -> None:
    g = GlobalDecl(Global("main", None, "out"), I32,
                   bindings={"cpp": Binding(BindingKind.TEMPLATE, "std::cout")})
    p = replace(program(), globals=(g,))
    assert 'global out: i32\n  bind cpp template "std::cout"\n' in to_text(p)
    assert_says_all(p)
    final = replace(p, globals=(replace(g, final=True),))
    assert "global final out: i32\n  bind" in to_text(final)
    assert_says_all(final)


def test_a_variable_of_a_class() -> None:
    p = program(classes=(ClassDecl(P, (), (FieldDecl("n", I32),)),))
    p = replace(p, globals=(GlobalDecl(Global("main", "P", "count"), I32, value=num(3)),))
    assert "global P.count: i32 = 3:i32\n" in to_text(p)
    assert_says_all(p)


def test_a_built_in_type_and_how_an_output_writes_it() -> None:
    p = program(builtins=(
        BuiltinDecl(ClassId("tpy", "int32"), I32, {"cpp": Binding(BindingKind.TYPE, "::int32_t")}),
        BuiltinDecl(ClassId("builtins", "whole"), BigInt())))
    assert """
module tpy
builtin int32 = i32
  bind cpp type "::int32_t"

module builtins
builtin whole = int
class list[T]""" in to_text(p)
    assert_says_all(p)


def test_flag_is_said() -> None:
    loop = main(locals=(LocalDecl("_e", BOOL, LocalKind.FLAG),
                        LocalDecl("ok", BOOL, LocalKind.FLAG),
                        LocalDecl("h", I32, LocalKind.HIDDEN), LocalDecl("_x", I32)))
    assert "  locals flag _e: bool, flag ok: bool, hidden h: i32, named _x: i32\n" \
        in to_text(loop, program(loop))
    assert_says_all(program(loop))


def test_path_is_short() -> None:
    with pytest.raises(ValueError, match="at most 3 steps"):
        Path(0, ("a", "b", "c", "d"))


def test_parts_alone() -> None:
    p = sample("lists")
    t = Ref(ClassType(ITEM), readonly=True)
    assert to_text(t, p) == "&readonly Item"
    path = Path(0, (Element(), "n"))
    assert to_text(path, p, LOOPS) == "k[*].n"
    path = Path(0, (Element(Argument(1)), Element(2)))
    assert to_text(path, p, LOOPS) == "k[t][2]"


def test_the_type_of_a_call_only_where_the_function_does_not_declare_it() -> None:
    p = Ref(ClassType(P))
    f = func("same", ("p", p), result=p, body=None)
    said = (call(f.id, read("q")), call(f.id, read("q"), gives=Ref(ClassType(P), readonly=True)))
    g = main(*map(ExprStmt, said), locals=(LocalDecl("q", p),))
    assert "  expr call same(read q)\n  expr call same(read q):&readonly P\n" in to_text(
        g, program(f, g))
    assert_says_all(program(f, g))


def test_a_store_into_a_local_named_like_a_part_of_a_function() -> None:
    names = ("lines", "locals", "effects", "bind", "kind")
    body = tuple(Store(Field(Local(n), "n"), num(1)) for n in names)
    p = program(main(*body, locals=tuple(LocalDecl(n, ClassType(P)) for n in names)))
    assert "  lines.n = 1:i32\n" in to_text(p)
    assert check(p) == ()
    assert_says_all(p)
    for n in names:  # as the first statement, too
        assert_says_all(program(main(Store(Field(Local(n), "n"), num(1)))))


def test_a_quoted_text_is_ascii_on_one_line() -> None:
    for plain, shown in (("a~", "a~"), (" ", " "), ("\x7f", "\\x7f"), ("\x1f", "\\x1f"),
                        ("\n", "\\n"), ("\xff", "\\xff"), ("\u0100", "\\u0100"),
                        ("\uffff", "\\uffff"), ("\U00010000", "\\U00010000"), ('"', '\\"')):
        assert quote(plain) == f'"{shown}"'
        assert ast.literal_eval(quote(plain)) == plain


def test_sets_are_written_in_one_order() -> None:
    names = [f"n{k}" for k in range(9)]
    params = tuple(ParamDecl(n, I32) for n in names)
    ps = [Path(k) for k in range(9)]
    f = FunctionDecl(FuncId("main", None, "g"), params, I32, NativeFunction(Effects(
        True, frozenset(ps), frozenset((p, Change.RESIZES) for p in ps),
        frozenset((p, ps[0]) for p in ps), frozenset(ps), fails=frozenset(names))),
                     may_interrupt=False)
    (line,) = [x for x in to_text(f, program(f)).splitlines() if "effects" in x]
    assert line == "  effects known; " + "; ".join([
        *(f"reads {n}" for n in names), *(f"resizes {n}" for n in names),
        *(f"keeps {n} <- n0" for n in names), *(f"result_from {n}" for n in names),
        *(f'fails "{n}"' for n in names)])
    v = op("add", num(1), num(2), checks=("zero_division", "range", "overflow"))
    assert to_text(v) == "add[overflow, range, zero_division](1:i32, 2:i32):i32"


def test_what_is_usual_is_not_said() -> None:
    """How a parameter of each type is written."""
    ps = tuple(ParamDecl(f"p{k}", t, owned) for k, (t, owned) in enumerate((
        (I32, False), (FixedInt(8, signed=False), False), (Float(), False), (Float(32), False),
        (BOOL, False), (BigInt(), False), (UNIT, False), (T, False), (T, True), (STR, True),
        (Ref(list_of(ClassType(P))), False), (list_of(T), True), (Ref(array_of(I32, 3)), False),
        (Borrowed(T, True), False))))
    usual = FunctionDecl(FuncId("main", None, "g"), ps, UNIT, None, type_params=params("T"),
                         may_interrupt=False)
    assert to_text(usual, program(usual)) == (
        "declare g[T](p0: i32, p1: u8, p2: f64, p3: f32, p4: bool, p5: int, p6: unit, p7: T, "
        "owned p8: T, owned p9: str, p10: &list[P], owned p11: list[T], p12: &Array[i32,3], "
        "p13: borrowed readonly T) -> unit\n")
    assert_says_all(program(usual))
    for name, kind in (("g", FunctionKind.METHOD), ("__init__", FunctionKind.INIT)):
        for native in (None, NativeFunction()):
            f = FunctionDecl(FuncId("main", "P", name, 9), (ParamDecl("self", Ref(ClassType(P))),),
                             UNIT, native, kind, may_interrupt=False)
            word = "declare" if native is None else "native"
            assert to_text(f, program(f)) == f"{word} P.{name}#9(self: &P) -> unit\n"
            assert_says_all(program(f))


def test_protocols_and_bounds() -> None:
    walks = ProtocolDecl(ClassId("main", "Walks"), params("T"), (
        ClassType(ClassId("typing", "Iterable"), (T,)), ClassType(ClassId("tpy", "Equatable"))))
    looks = FunctionDecl(FuncId("main", "Walks", "looks"), (ParamDecl("self", Ref(SELF, True)),),
                         Borrowed(SELF), None, FunctionKind.METHOD, params("T"),
                         may_interrupt=False)
    f = FunctionDecl(FuncId("main", None, "f"), (ParamDecl("w", TypeVar("W")),), UNIT, (),
                     type_params=(*params("T"), TypeParam(
                         "V", ParamKind.VALUE, ClassType(ClassId("tpy", "Equatable"))),
                         *params(N="number", W=ClassType(walks.id, (Borrowed(T),)))),
                     may_interrupt=False)
    p = program(looks, f, protocols=(walks,))
    assert check(p) == ()
    text = to_text(p)
    for line in ("protocol Walks[T] extends Iterable[T], Equatable",
                 "declare Walks.looks[T](self: &readonly Self) -> borrowed Self",
                 "fn f[T, V: value Equatable, N: number, W: Walks[borrowed T]](w: W) -> unit"):
        assert f"\n{line}\n" in text
    assert_says_all(p)


def test_a_parameter_that_is_not_there_is_shown_by_its_number() -> None:
    f = func("g", ("a", I32), body=None)
    p = program(f)
    assert to_text(Path(1, ("n",)), p, f) == "$1.n"
    assert to_text(Path(-1), p, f) == "$-1"


def test_unusual_declarations_are_said() -> None:
    odd = replace(library(FuncId("main", "P", "make"),
                           (ParamDecl("n", I32),), I32, "x"), kind=FunctionKind.FUNCTION)
    text = to_text(program(odd))
    assert "native P.make[T](n: i32) -> i32\n  kind function\n" in text
    assert_says_all(program(odd))


def test_flags_of_a_call_are_said() -> None:
    f = main(ExprStmt(replace(call(SHOW.id), target=Fixed(SHOW.id, True))))
    assert "expr call new show()" in to_text(f, program(f))


def test_the_order_of_arguments_is_said() -> None:
    v = replace(call(SHOW.id, text("a"), num(1)), order=(1, 0))
    assert "expr call show(\"a\":str, 1:i32) order [1, 0]\n" in to_text(program(main(ExprStmt(v))))


def test_a_very_long_length() -> None:
    p = program(main(locals=(LocalDecl("a", array_of(I32, 10**4400)),)))
    assert check(p) == ()
    assert_says_all(p)
    assert "Array[i32,0x" in to_text(p)


@pytest.mark.parametrize("elements", [
    ((2, Elements.COPIED),), ((-1, Elements.COPIED),),
    ((0, Elements.COPIED), (0, Elements.NOTHING))])
def test_what_is_said_of_an_argument_that_is_not_there(
        elements: tuple[tuple[int, Elements], ...]) -> None:
    """The text has no place for it, so it is not lost in silence."""
    v = replace(call(SHOW.id, text("a"), num(1)), elements=elements)
    with pytest.raises(ValueError, match="is not about the 2 arguments of a call"):
        to_text(program(main(ExprStmt(v))))
