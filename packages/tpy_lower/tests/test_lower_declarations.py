"""The declarations as sema registered them, read as THIR."""

from __future__ import annotations

from contextvars import Context
from dataclasses import replace
from pathlib import Path

import pytest

from compiled import Read, compiled, program, read
from tpy_lower import MissingFact, NotSupported, declarations
from tpy_lower.declarations import Decl, Id, _leave_out_users, func_ids
from tpy_lower.errors import Unlowered
from tpy_lower.sema.registered import tables
from tpy_thir import (
    SELF, Argument, BigInt, Binding, BindingKind, Bool, Borrowed, Bytes, Change, ClassDecl, ClassId,
    ClassType, Effects, Element, Failure, FieldDecl, FixedInt, FuncId, FunctionDecl, FunctionKind,
    NativeClass, ParamDecl, ParamKind, Path as Part, Program, ProtocolDecl, Ref,
    Str, Type, TypeParam, TypeVar, Unit, to_text,
)
from tpyc.facts import FactNotFinal
from tpyc.typesys import FunctionInfo

SOURCE = '''
from typing import Iterable
from tpy import Array, Own, int32, nocopy, readonly

class P:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def __copy__(self) -> Own["P"]:
        return P(self.n)

@nocopy
class Q:
    names: list[str]

    def __init__(self) -> None:
        self.names = []

class Plain:
    n: int32
    name: str

class WithDefault:
    n: int32 = 5

class HoldsDefault:
    w: WithDefault

    def __init__(self, w: Own[WithDefault]) -> None:
        self.w = w

class Pair[T]:
    a: T
    b: T

    def __init__(self, a: Own[T], b: Own[T]) -> None:
        self.a = a
        self.b = b

    @staticmethod
    def count() -> int32:
        return 2

def mix(p: P, q: Own[Q], a: Array[int32, 3], s: str, big: int) -> P:
    return p

def keep(a: Own[str], b: str) -> None:
    pass

def first(xs: readonly[Iterable[P]]) -> int32:
    for x in xs:
        return x.n
    return 0

class NoWay:
    n: int32

    def __init__(self, t: tuple[int32, int32]) -> None:
        self.n = t[0]

    @staticmethod
    def count() -> int32:
        return 2

def pairs(xs: list[tuple[int32, int32]]) -> int32:
    return len(xs)

def worst(e: ValueError) -> int32:
    return 1

def main() -> None:
    p = P(1)
    print(mix(p, Q(), [1, 2, 3], "x", 1).n, Plain().n, WithDefault().n)

main()
'''

LIST = ClassId("builtins", "list")
P = ClassType(ClassId("__main__", "P"))
T = TypeVar("T")


@pytest.fixture(scope="module")
def source(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("program") / "main.py"
    path.write_text(SOURCE)
    return path


@pytest.fixture(scope="module")
def found(source: Path) -> Read:
    return read(source)


@pytest.fixture(scope="module")
def whole(found: Read) -> Program:
    return program(found.declarations)


def function(whole: Program, owner: str | None, name: str, *takes: str) -> FunctionDecl:
    """The one with these parameters; without any, the only one of the name."""
    fs = [f for f in whole.functions if (f.id.owner, f.id.name) == (owner, name)]
    if takes:
        fs = [f for f in fs if takes == tuple(
            ("owned " if p.owned else "") + to_text(p.type, whole) for p in f.params)]
    [f] = fs
    return f


def effects(f: FunctionDecl) -> Effects:
    assert f.native is not None
    return f.native.effects


def native(c: ClassDecl) -> NativeClass:
    assert c.native is not None
    return c.native


def cls(found: Read, module: str, name: str) -> ClassDecl:
    [c] = [c for c in found.declarations.classes if c.id == ClassId(module, name)]
    return c


def types(f: FunctionDecl) -> list[Type]:
    return [p.type for p in f.params]


def test_every_registered_function_is_there_once(found: Read) -> None:
    left_out = [i for i in found.declarations.left_out if isinstance(i, FuncId)]
    ids = [*(f.id for f in found.declarations.functions), *left_out]
    made = {i.owner for i in ids if i.name == "__init__" and i.owner in ("Plain", "WithDefault")}
    assert len(set(ids)) == len(ids) == found.registered + len(made) == found.registered + 2
    assert found.registered > 1300


def test_what_modules_share_is_looked_at_once(source: Path) -> None:
    with compiled(source) as modules:
        found = [id(t) for t, _ in tables(modules, "records", "protocols", "functions")]
    assert len(found) == len(set(found)) > 10


def test_needs_the_compiler(source: Path) -> None:
    with compiled(source) as modules:
        pass
    # The repository's conftest.py keeps a compiler active.
    with pytest.raises(RuntimeError, match="No active compiler"):
        Context().run(declarations, modules)


# ------------------------------------------------------------------ functions

def test_a_function_of_the_user(whole: Program) -> None:
    f = function(whole, None, "mix")
    array = ClassType(ClassId("tpy", "Array"), (FixedInt(32), 3))
    assert f.id.module == "__main__"
    assert types(f) == [Ref(P), ClassType(ClassId("__main__", "Q")), Ref(array), Str(), BigInt()]
    assert [p.owned for p in f.params] == [False, True, False, False, False]
    assert (f.result, f.kind, f.body) == (Ref(P), FunctionKind.FUNCTION, None)


def test_what_a_method_is_called_on(whole: Program) -> None:
    xs = ClassType(LIST, (T,))
    assert types(function(whole, "list", "__iter__", "&readonly list[T]")) == [
        Ref(xs, readonly=True)]
    assert types(function(whole, "list", "__iter__", "owned list[T]")) == [xs]
    assert types(function(whole, "list", "clear")) == [Ref(xs)]
    assert types(function(whole, "str", "lstrip", "str")) == [Str()]
    count = function(whole, "Pair", "count")
    assert (count.kind, count.params, count.type_params) == (
        FunctionKind.FUNCTION, (), (TypeParam("T"),))


def test_an_iterator_says_what_it_hands_out(whole: Program) -> None:
    def gives(owner: str, me: str) -> Type:
        return function(whole, owner, "__iter__", me).result

    iterator = ClassId("typing", "Iterator")
    assert gives("list", "&readonly list[T]") == ClassType(iterator, (Borrowed(T),))
    assert gives("list", "owned list[T]") == ClassType(iterator, (T,))
    assert gives("set", "&readonly set[T]") == ClassType(iterator, (Borrowed(T, readonly=True),))


def test_what_a_protocol_asks_for(found: Read, whole: Program) -> None:
    protocols = {p.id.name: p for p in found.declarations.protocols}
    assert protocols["Iterator"] == ProtocolDecl(ClassId("typing", "Iterator"), (TypeParam("T"),))
    next_ = function(whole, "Iterator", "__next__")
    assert (types(next_), next_.result, next_.body, next_.type_params) == (
        [Ref(SELF)], T, None, (TypeParam("T"),))
    assert function(whole, "Iterator", "__iter__").result == Borrowed(SELF)
    assert types(function(whole, "Sized", "__len__")) == [Borrowed(SELF, readonly=True)]
    fixed = ClassType(ClassId("tpy", "AnyFixedInt"))
    assert protocols["AnyFixedSigned"].extends == (fixed,)
    assert protocols["AnyFixedInt"].extends == ()


def test_a_parameter_with_a_protocol_takes_any_type_that_has_it(whole: Program) -> None:
    f = function(whole, None, "len")
    assert (f.type_params, types(f)) == (
        (TypeParam("I", bound=ClassType(ClassId("typing", "Sized"))),),
        [Borrowed(TypeVar("I"), readonly=True)])
    init = function(whole, "list", "__init__", "&readonly list[T]", "I")
    iterable = ClassId("typing", "Iterable")
    assert init.type_params == (TypeParam("T"), TypeParam("I", bound=ClassType(iterable, (T,))))
    assert init.params[1] == ParamDecl("iterable", TypeVar("I"))
    # What is only lent is said in the argument of the protocol.
    first = function(whole, None, "first")
    assert first.type_params == (TypeParam("I", bound=ClassType(iterable, (Ref(P),))),)


def test_a_value_that_is_taken_over(whole: Program) -> None:
    f = function(whole, None, "keep")
    assert f.params == (ParamDecl("a", Str(), owned=True), ParamDecl("b", Str()))


def test_a_type_parameter_declared_again_is_written_once(whole: Program) -> None:
    f = function(whole, "list", "__contains__")
    equatable = ClassType(ClassId("tpy", "Equatable"))
    assert f.type_params == (TypeParam("T", bound=equatable), TypeParam("U"))


def test_bindings(found: Read, whole: Program) -> None:
    def cpp(owner: str, name: str, *takes: str) -> Binding:
        f = function(whole, owner, name, *takes)
        assert f.native is not None
        return f.native.bindings["cpp"]

    assert cpp("list", "append") == Binding(BindingKind.METHOD, "push_back")
    assert cpp("list", "__getitem__", "&readonly list[T]", "i32") == Binding(
        BindingKind.FUNCTION, "tpy::__getitem__")
    assert cpp("str", "lstrip", "str") == Binding(
        BindingKind.TEMPLATE, "::tpy::str_lstrip({self})")
    assert native(cls(found, "builtins", "list")).bindings["cpp"] == Binding(
        BindingKind.TYPE, "::std::vector")


def test_effects(whole: Program) -> None:
    at = Part(0, (Element(Argument(1)),))
    get = function(whole, "list", "__getitem__", "&list[T]", "i32")
    e = effects(get)
    assert (e.known, e.reads, e.writes, e.result_from) == (True, {at, Part(1)}, frozenset(), {at})
    put = effects(function(whole, "list", "__setitem__", "&list[T]", "i32", "owned T"))
    assert (put.writes, put.keeps) == ({(at, Change.REPLACES)}, {(at, Part(2))})
    drop = effects(function(whole, "list", "__delitem__", "&list[T]", "i32"))
    assert drop.writes == {(Part(0), Change.RESIZES)}
    append = effects(function(whole, "list", "append"))
    # It keeps its argument and says that it touches nothing else.
    assert append.known
    assert append.writes == {(Part(0), Change.RESIZES)}
    assert append.keeps == {(Part(0, (Element(),)), Part(1))}
    assert append.fails == {Failure.ANY}
    lstrip = function(whole, "str", "lstrip", "str")
    assert lstrip.result == ClassType(ClassId("tpy", "StrView"))
    assert effects(lstrip).result_from == {Part(0)}


def test_a_function_and_its_unchecked_form_say_the_same(found: Read) -> None:
    checked = {"unchecked_get": "__getitem__", "unchecked_set": "__setitem__"}
    functions = found.declarations.functions
    pairs = [(f, g) for g in functions if g.id.name in checked for f in functions
             if replace(f.id, overload=0) == replace(g.id, name=checked[g.id.name], overload=0)
             and [p.type for p in f.params] == [p.type for p in g.params]]
    assert len(pairs) > 5
    for f, unchecked in pairs:
        assert effects(unchecked) == effects(f)


# -------------------------------------------------------------------- classes

def test_a_class_of_the_user(found: Read) -> None:
    c = cls(found, "__main__", "P")
    assert c.fields == (FieldDecl("n", FixedInt(32)),)
    assert c.copyable == ()
    q = cls(found, "__main__", "Q")
    assert q.fields == (FieldDecl("names", ClassType(LIST, (Str(),))),) and q.copyable is None
    pair = cls(found, "__main__", "Pair")
    assert (pair.type_params, pair.copyable) == ((TypeParam("T"),), ("T",))


def test_a_class_without_a_constructor_gets_one(found: Read, whole: Program) -> None:
    c = cls(found, "__main__", "Plain")
    assert c.copyable == ()
    init = function(whole, "Plain", "__init__")
    assert (types(init), init.result, init.kind) == (
        [Ref(ClassType(c.id))], Unit(), FunctionKind.INIT)


def test_what_the_library_says_about_its_classes(found: Read) -> None:
    def flags(name: str, module: str = "tpy") -> set[str]:
        c = cls(found, module, name)
        return {f for f in ("carries_ref", "fixed_array") if getattr(c.native, f)} | (
            {"value"} if c.value else set())

    assert flags("list", "builtins") == set()
    assert flags("Array") == {"fixed_array"}
    assert flags("String") == {"value"}
    for view in ("Span", "StrView", "BytesView"):
        assert flags(view) == {"value", "carries_ref"}
    like = {n: native(cls(found, m, n)).like for m, n in (
        ("tpy", "String"), ("tpy", "StrView"), ("tpy", "BytesView"), ("builtins", "bytearray"),
        ("builtins", "list"))}
    assert like == {"String": Str(), "StrView": Str(), "BytesView": Bytes(), "bytearray": Bytes(),
                    "list": None}
    copyable = {n: cls(found, m, n).copyable for m, n in (
        ("builtins", "list"), ("builtins", "dict"), ("tpy", "Array"), ("tpy", "Span"),
        ("tpy", "String"), ("tpy", "SpanIter"))}
    assert copyable == {"list": ("T",), "dict": ("K", "V"), "Array": ("T",), "Span": (),
                        "String": (), "SpanIter": None}
    assert cls(found, "tpy", "Array").type_params == (
        TypeParam("T"), TypeParam("N", ParamKind.NUMBER))
    assert cls(found, "builtins", "list").home == "tpy._builtins._list"


# --------------------------------------------------------- what has no THIR yet

def reason(found: Read, owner: str | None, name: str) -> set[str]:
    return {str(e) for i, e in found.declarations.left_out.items()
            if (getattr(i, "owner", None), i.name) == (owner, name)}


def test_what_is_left_out_says_why(found: Read) -> None:
    assert reason(found, None, "Ptr") == {"a Ptr is not supported yet"}
    assert reason(found, None, "BaseException") == {
        "a class with @native and fields is not supported yet"}
    assert reason(found, None, "pairs") == {"a tuple is not supported yet"}
    assert reason(found, None, "ValueError") == {"a class with a base class is not supported yet"}
    assert reason(found, None, "isinstance") == {
        "a function the compiler handles itself is not supported yet"}
    assert reason(found, None, "Optional") == {
        "a name that only means something in an annotation is not supported yet"}


def test_only_the_constructor_that_has_no_thir_is_left_out(found: Read) -> None:
    assert reason(found, "NoWay", "__init__") == {"a tuple is not supported yet"}
    assert reason(found, "NoWay", "count") == reason(found, None, "NoWay") == set()


def test_who_uses_what_is_left_out_is_left_out(found: Read) -> None:
    assert reason(found, None, "ValueError") == {"a class with a base class is not supported yet"}
    assert reason(found, None, "worst") == {"a use of builtins.ValueError is not supported yet"}


EMITS = """__tpy__ = {"mod": "macro"}
from tpyc.macro_api import ast, call_macro, types

@call_macro
def second(ctx):
    for n in (1, 2):
        name = ctx.emit_function("helper", [], types.int32, [ast.return_(ast.int_lit(n))])
    return ast.call(name)
"""


def test_a_function_whose_body_sema_skips_may_be_interrupted(tmp_path: Path) -> None:
    """Nothing calls the first function of the macro. Its declaration is there all the same."""
    (tmp_path / "emits.py").write_text(EMITS)
    main = tmp_path / "main.py"
    main.write_text("from emits import second\nprint(second())\n")
    with compiled(main) as modules:
        unknown = []
        for f, fid in func_ids(modules):
            try:
                if isinstance(f.info, FunctionInfo):
                    f.info.may_interrupt_answer()
            except FactNotFinal:
                unknown.append(fid)
        found = declarations(modules)
    [skipped] = unknown
    assert skipped not in found.left_out
    assert [f.may_interrupt for f in found.functions if f.id == skipped] == [True]


def test_a_bound_whose_steps_are_not_known_leaves_its_user_out() -> None:
    """Whether the elements are handed over could not be told."""
    walked, above = ClassId("m", "Walked"), ClassId("m", "Above")
    f, other, step = (FuncId("m", None, "f"), FuncId("m", None, "other"),
                      FuncId("m", "Above", "__iter__"))
    found: dict[Id, Decl] = {
        above: ProtocolDecl(above), walked: ProtocolDecl(walked, (), (ClassType(above),)),
        f: FunctionDecl(f, (), Unit(), None, type_params=(
            TypeParam("I", bound=ClassType(walked)),), may_interrupt=False),
        other: FunctionDecl(other, (), ClassType(walked), None, may_interrupt=False)}
    left_out: dict[Id, Unlowered] = {step: NotSupported(None, "a tuple")}
    _leave_out_users(found, left_out)
    assert found.keys() == {above, walked, other}
    assert str(left_out[f]) == "a use of m.Above.__iter__ is not supported yet"


def test_every_registered_class_is_accounted_for(found: Read) -> None:
    """There, or left out with a reason."""
    ids = {*(c.id for c in found.declarations.classes),
           *(p.id for p in found.declarations.protocols),
           *(b.id for b in found.declarations.builtins),
           *(i for i in found.declarations.left_out if isinstance(i, ClassId))}
    assert ids == found.classes
    assert {b.id.name for b in found.declarations.builtins} == {
        "int", "bool", "float", "float32", "char", "str",
        "bytes", "int8", "int16", "int32", "int64", "uint8", "uint16", "uint32", "uint64"}


def test_errors() -> None:
    e = MissingFact(3, "copy verdict for this value", "sema")
    assert (str(e), e.line) == ("internal: no copy verdict for this value (from sema)", 3)
    n = NotSupported(None, "a tuple")
    assert (str(n), n.what, n.line) == ("a tuple is not supported yet", "a tuple", None)


ORDER = '''
from dataclasses import dataclass
from typing import Protocol
from tpy import dispatch, int32

@dispatch
def zeta(a: int32) -> int32:
    return a

def use(w: Walrus) -> int32:
    return w.size

@dispatch
def zeta(a: str) -> int32:
    return 1

class Walrus:
    n: int32

    def __init__(self) -> None:
        self.n = 0

    @dispatch
    def put(self, a: str) -> None:
        self.n = 1

    @property
    def size(self) -> int32:
        return self.n

    def grow(self) -> None:
        self.n += 1

    @dispatch
    def put(self, a: int32) -> None:
        self.n = a

@dataclass
class Made:
    n: int32

    def early(self) -> int32:
        return self.n

class Ask(Protocol):
    def later(self) -> int32: ...
    def before(self) -> int32: ...

class Ant:
    n: int32

@dispatch
def zeta(a: bool) -> int32:
    return 2

def alpha() -> int32:
    return 3
'''


def test_declarations_come_in_source_order(tmp_path: Path) -> None:
    (tmp_path / "main.py").write_text(ORDER)
    d = read(tmp_path / "main.py").declarations
    mine = [f for f in d.functions if f.id.module == "__main__"]
    assert [(f.id.name, f.id.overload, f.params[0].type if f.params else None)
            for f in mine if f.id.owner is None] == [
        ("zeta", 0, FixedInt(32)), ("use", 0, Ref(ClassType(ClassId("__main__", "Walrus")))),
        ("zeta", 1, Str()), ("zeta", 2, Bool()), ("alpha", 0, None)]
    assert [(f.id.name, f.id.overload, f.params[-1].type)
            for f in mine if f.id.owner == "Walrus"][1:] == [
        ("put", 0, Str()), ("size", 0, Ref(ClassType(ClassId("__main__", "Walrus")), True)),
        ("grow", 0, Ref(ClassType(ClassId("__main__", "Walrus")))), ("put", 1, FixedInt(32))]
    assert [c.id.name for c in d.classes if c.id.module == "__main__"] == ["Walrus", "Made", "Ant"]
    assert [f.id.name for f in mine if f.id.owner == "Ask"] == ["later", "before"]
    # What the macro adds stands nowhere in the source.
    assert [f.id.name for f in mine if f.id.owner == "Made"][0] == "early"
    # Nor does the constructor that no class declares.
    assert mine[-1].id == FuncId("__main__", "Ant", "__init__")
