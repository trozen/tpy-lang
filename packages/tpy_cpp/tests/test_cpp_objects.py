"""The C++ of classes and their objects, with the answers from the analysis written by hand.
`P` has a number `n`, `R` a text `name`."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import replace
from typing import Any

import pytest

from thir_samples import (
    BOOL, BUILTINS, I32, P, P_INIT, R, R_INIT, STR, UNIT, VIEWS, borrow, call, func, is_kept,
    num, op, read, reads_given, text, through,
)
from tpy_cpp import Home, Source, Sources, print_program
from tpy_mir import BodyId, Gaps, Keep, MirResult, MissingAnswer, Saves, Slot, Storage, Table
from tpy_thir import (
    BigInt, Binding, BindingKind, Block, Borrow, Bytes, Call, ClassDecl, ClassId, ClassType,
    Convert, Copy, Effects, ExprStmt, Field, FieldDecl, FixedInt, Float, FuncId, FunctionDecl,
    FunctionKind, Global, GlobalDecl, If, Literal, Local, LocalDecl, LocalKind, Module, Move,
    NativeFunction, ParamDecl, Pointee, Program, Read, Ref, Return, Stmt, Store, Type, Value,
    While, check, number, walk,
)

OBJ, REF, LOOK = ClassType(P), Ref(ClassType(P)), Ref(ClassType(P), readonly=True)
HOMES = {name: Home(f"app::{name}", f"{name}.hpp") for name in ("main", "other", "third")}
HIDDEN = LocalKind.HIDDEN


def new(n: int | Value = 1) -> Call:
    return call(P_INIT.id, num(n) if isinstance(n, int) else n, new=True)


def lend(name: str = "h", value: Value | None = None) -> Block:
    """A new object, kept in the variable `name`, as a reference."""
    return Block((Store(Local(name), value or new()),), borrow(name))


def make(name: str, value: Value | None = None) -> Stmt:
    return Store(Local(name), value or new())


def of(name: str) -> Read:
    """`name.n` of an object."""
    return Read(Field(Local(name), "n"))


def method(name: str, *more: tuple[str, Type], cls: ClassId = P, result: Type = UNIT,
           readonly: bool = False, body: tuple[Stmt, ...] = ()) -> FunctionDecl:
    return FunctionDecl(FuncId(cls.module, cls.name, name), (
        ParamDecl("self", Ref(ClassType(cls), readonly)),
        *(ParamDecl(n, t, owned=isinstance(t, ClassType)) for n, t in more)), result, body,
        FunctionKind.METHOD, may_interrupt=False)


def run(fn: FunctionDecl, *args: Value) -> Call:
    return call(fn.id, *args, gives=fn.result)


def init(*body: Stmt, params: tuple[tuple[str, Type], ...] = (),
         cls: ClassId = P) -> FunctionDecl:
    return replace(method("__init__", *params, cls=cls, body=body), kind=FunctionKind.INIT)


BUMP = method("bump", ("by", I32), body=(
    Store(through("self", "n"), op("add", Read(through("self", "n")), read("by"),
                                    checks=("overflow",))),))
GET = method("get", result=I32, readonly=True, body=(Return(Read(through("self", "n"))),))
SAME = func("same", ("p", REF), result=REF, body=(Return(read("p")),))
SEES = func("sees", ("p", LOOK), result=LOOK, body=(Return(read("p")),))
ON = func("on", ("p", OBJ), result=OBJ, body=(Return(Move(Local("p"))),))
RENAME = method("rename", ("s", STR), cls=R, body=(Store(through("self", "name"), read("s")),))
CLASSES = tuple(ClassDecl(c, (), (FieldDecl(field, t),), copyable=())
                for c, field, t in ((P, "n", I32), (R, "name", STR)))
HELPERS = (P_INIT, R_INIT, BUMP, GET, SAME, SEES, ON, RENAME)


def result(fn: FunctionDecl, saved: Mapping[int | None, Saves] | None = None,
           slots: Mapping[str, Slot] | None = None) -> MirResult:
    """Nothing is saved but `saved`, and no store takes a variable over. The stores of a constructor
    lead, all of them."""
    r = MirResult(Table("slots", slots or {}), moves=Table("moves", {
        n: False for _, n in reads_given(fn)}))
    for n in walk(fn.statements):
        units = ([n] if isinstance(n, Stmt) else []) + (
            [n.cond] if isinstance(n, (If, While)) else [n.value] if isinstance(n, Block) else [])
        for unit in units:
            assert unit.number is not None
            r.saves.put(unit.number, (saved or {}).get(unit.number, Saves()))
    for p in fn.params:
        if p.type in (STR, Bytes(), BigInt()):
            r.storage.put(p.name, Storage.VIEW)
    if fn.kind is FunctionKind.INIT:
        first = [s.number for s in fn.statements if isinstance(s, Store)]
        r = replace(r, leading=tuple(n for n in first if n is not None))
    return r


def _cpp_name(name: str) -> str:
    """As the compiler's: C++ keeps every name with `__` in front for itself."""
    return f"py{name}" if name.startswith("__") else {"new": "new_"}.get(name, name)


def files(*functions: FunctionDecl, results: Mapping[FuncId, MirResult] | None = None,
          code: FunctionDecl | None = None, classes: tuple[ClassDecl, ...] = CLASSES,
          globals: tuple[GlobalDecl, ...] = (), sources: Mapping[str, Source] | None = None,
          ) -> dict[str, Sources]:
    given = {fn.id for fn in functions}
    code = code or number(func("__init__"))
    all_ = tuple(number(fn) if fn.statements and fn.statements[0].number is None else fn
                 for fn in (*(h for h in HELPERS if h.id not in given), *functions, code))
    modules = (*map(Module, ("builtins", "tpy", "other", "third")), Module("main", code.id))
    program = Program(modules, all_, (*VIEWS, *classes), (), globals, "main", BUILTINS)
    assert check(program) == ()
    answers = {fn.id: (results or {}).get(fn.id) or result(fn) for fn in all_}
    return print_program(program, answers, HOMES, _cpp_name, is_kept,
                         sources=sources or {})


def f(*statements: Stmt, result: Type = UNIT, params: tuple[tuple[str, Type], ...] = (),
      hidden: tuple[str, ...] = (), **locals: Type) -> FunctionDecl:
    """`hidden`: objects that have no name in the source."""
    got = func("f", *params, result=result, body=statements)
    return number(replace(got, locals=(
        *(LocalDecl(name, t) for name, t in locals.items()),
        *(LocalDecl(name, OBJ, HIDDEN) for name in hidden))), lambda n: 1)


def at(place: Any, position: int = 0, **how: Any) -> Slot:
    """Of a variable that a statement declares, with its first value if it says no other."""
    return replace(Slot(BodyId(), position, place.number, starts=True), **how)


def inside(block: Any) -> Slot:
    """Of an object that is gone with its statement."""
    return Slot(BodyId(block.number), 0, block.body[0].number, starts=True)


def body(fn: FunctionDecl, saved: Mapping[int | None, Saves] | None = None,
         more: tuple[FunctionDecl, ...] = (), slots: Mapping[str, Slot] | None = None,
         **options: Any) -> list[str]:
    code = files(*more, fn, results={fn.id: result(fn, saved, slots)}, **options)["main"].code
    lines = code[code.index(f" {fn.id.name}("):].split("\n")
    return [line.removeprefix("    ") for line in lines[1:lines.index("}")]]


def test_the_files_of_a_module_with_classes() -> None:
    q = method("q", ("p", REF), result=REF, body=(Return(read("p")),))
    source = Source({GET.id: ["def get(self) -> int:"]}, {GET.id: ["def get(self) -> int:"]})
    got = files(q, sources={"main": source})["main"]
    assert got.header == """\
// Generated by TurboPython Compiler
#pragma once

#include <tpy/tpy.hpp>

namespace app::main {

struct P;
struct R;

struct P {
    int32_t n{};

    explicit P(int32_t n);
    explicit P(::tpy::Placeholder) {}

    void bump(int32_t by);
    // def get(self) -> int:
    int32_t get() const;

    P& q(P& p);
};

struct R {
    std::string name;

    explicit R(std::string_view name);
    explicit R(::tpy::Placeholder) {}

    void rename(std::string_view s);
};

P& same(P& p);
const P& sees(const P& p);
P on(P&& p);
void __tpy_init();

inline P::P(int32_t n)
    : n(n) {}

inline R::R(std::string_view name)
    : name(name) {}

inline void P::bump(int32_t by) {
    this->n = ::tpy::add_check<int32_t>(this->n, by);
}

// def get(self) -> int:
inline int32_t P::get() const {
    return this->n;
}

inline void R::rename(std::string_view s) {
    this->name = s;
}

inline P& P::q(P& p) {
    return p;
}

} // namespace app::main
"""
    assert "P on(P&& p) {\n    return p;\n}" in got.code


def test_a_constructor() -> None:
    fn = number(init(Store(through("self", "n"), num(2)), params=(("n", I32),)))
    header = files(fn, results={fn.id: replace(result(fn), leading=())})["main"].header
    # The body may read a field before it has its value.
    assert "    int32_t n{};\n" in header
    assert "inline P::P(int32_t n) {\n    this->n = 2;\n}" in header


@pytest.mark.parametrize("t, value, cpp", [
    (I32, 3, "int32_t m{3};"), (FixedInt(64), -2**63, "int64_t m{-9223372036854775807 - 1};"),
    (Float(), 0.5, "double m{0.5};"), (STR, "a", 'std::string m{"a"};'),
    (STR, "a\0b", 'std::string m{"a\\000b"sv};'), (STR, "", 'std::string m{""};'),
    (BOOL, False, "bool m{false};"), (BigInt(), 3, "::tpy::BigInt m{::tpy::BigInt(3)};"),
    (Bytes(), b"ab", '::tpy::Bytes m{::tpy::bytes_literal("ab", 2)};'),
])
def test_a_field_with_a_default(t: Type, value: Any, cpp: str) -> None:
    classes = (replace(CLASSES[0], fields=(
        FieldDecl("n", I32), FieldDecl("m", t, Literal(value, t)))), CLASSES[1])
    header = files(classes=classes)["main"].header
    assert f"    {cpp}\n" in header
    # C++ has to be told what `sv` means before the class that uses it.
    sv = "using namespace std::string_view_literals;"
    assert (sv in header) == ("sv" in cpp)
    assert sv not in header[header.index("struct P {"):]
    # A constructor that sets the field takes nothing away: the one for a placeholder does not.
    fn = number(init(Store(through("self", "n"), num(1)),
                     Store(through("self", "m"), Literal(value, t))))
    got = files(fn, classes=classes)["main"].header
    assert "\n    : n(1), m(" in got and f"    {cpp}\n" in got


ONCE = (ClassDecl(P, (), (FieldDecl("n", I32), FieldDecl("r", ClassType(R)))), CLASSES[1])


@pytest.mark.parametrize("readonly", [False, True])
@pytest.mark.parametrize("may_interrupt, guard", [
    (False, ""), (True, "    ::tpy::DeferSignals __tpy_defer_signals;\n")])
def test_what_runs_where_an_object_ends(may_interrupt: bool, guard: str, readonly: bool) -> None:
    end = replace(method("__del__", readonly=readonly, body=(ExprStmt(num(1)),)),
                  may_interrupt=may_interrupt)
    header = files(end, classes=ONCE)["main"].header
    assert """struct P {
    int32_t n{};
    R r;
    bool __tpy_owned_ = true;

    explicit P(int32_t n);
    explicit P(::tpy::Placeholder) : r(::tpy::Placeholder{}), __tpy_owned_(false) {}
    P(P&& __other) noexcept : n(std::move(__other.n)), r(std::move(__other.r)), \
__tpy_owned_(std::exchange(__other.__tpy_owned_, false)) {}
    P& operator=(P&& __other) noexcept {
        if (this != &__other) {
            this->~P();
            new (this) P(std::move(__other));
        }
        return *this;
    }
    ~P();
""" in header
    assert ("inline P::~P() {\n    if (!this->__tpy_owned_) return;\n" + guard
            + "    (void)1;\n}\n") in header
    # One without such an end has nothing of all that.
    other = header[header.index("struct R {"):]
    assert "owned" not in other[:other.index("};")]


def test_a_class_that_says_that_it_cannot_be_copied() -> None:
    around = ClassDecl(ClassId("main", "O"), (), (FieldDecl("p", OBJ),))
    header = files(classes=(replace(CLASSES[0], copyable=None), CLASSES[1], around))["main"].header
    assert """    explicit P(::tpy::Placeholder) {}
    P(const P&) = delete;
    P& operator=(const P&) = delete;
    P(P&&) = default;
    P& operator=(P&&) = default;
""" in header
    # C++ cannot copy a class with such a field either.
    assert "O&" not in header and header.count("= delete") == 2


def test_what_the_end_of_an_object_without_a_name_reads_stays_in_it() -> None:
    def read_of(value: Value) -> Read:
        return Read(Field(Pointee(value), "name"))

    def block_of(fn: FunctionDecl) -> Block:
        return next(n for n in walk(fn.statements) if isinstance(n, Block))

    made = lend("h", call(R_INIT.id, text("a"), new=True))
    fn = replace(f(Return(read_of(made)), result=STR), locals=(
        LocalDecl("h", ClassType(R), HIDDEN),))
    field = next(n.number for n in walk(fn.statements)
                 if isinstance(n, Read) and isinstance(n.place, Field))
    for takes, cpp in ((True, 'R("a").name'), (False, '::tpy::as_mut_lvalue(R("a")).name')):
        answers = replace(result(fn, slots={"h": inside(block_of(fn))}),
                          moves=Table("moves", {field: takes}))
        assert cpp in files(fn, results={fn.id: answers})["main"].code
    # Nobody is asked where it is only lent, as to a native function that may take it by value.
    say = FunctionDecl(FuncId("other", None, "say"), (ParamDecl("s", STR),), UNIT, NativeFunction(
        Effects(), {"cpp": Binding(BindingKind.TEMPLATE, "say({0})")}), may_interrupt=False)
    fn = replace(f(ExprStmt(call(say.id, read_of(made), gives=UNIT))), locals=fn.locals)
    answers = replace(result(fn, slots={"h": inside(block_of(fn))}), moves=Table("moves", {}))
    ending = (tuple(replace(c, copyable=None) for c in CLASSES), method("__del__", cls=R))
    for classes, *end, cpp in ((*ending, 'say(::tpy::as_mut_lvalue(R("a")).name)'),
                               (CLASSES, 'say(R("a").name)')):
        assert cpp in files(say, *end, fn, results={fn.id: answers}, classes=classes)["main"].code
    # A copy of an object in one is made of what may not be moved from.
    o = ClassId("main", "O")
    make_o = init(Store(through("self", "r"), Move(Local("r"))), params=(("r", ClassType(R)),),
                  cls=o)
    fn = f(Return(Copy(Borrow(Field(Pointee(lend("h", call(
        make_o.id, call(R_INIT.id, text("a"), new=True), gives=ClassType(o), new=True))), "r")))),
        result=ClassType(R))
    fn = replace(fn, locals=(LocalDecl("h", ClassType(o), HIDDEN),))
    answers = result(fn, slots={"h": inside(block_of(fn))})
    code = files(number(make_o), fn, results={fn.id: answers}, classes=(
        *CLASSES, ClassDecl(o, (), (FieldDecl("r", ClassType(R)),), copyable=())))["main"].code
    assert 'return R(::tpy::as_lvalue(O(R("a")).r));' in code


def test_a_constructor_that_only_takes_its_own_class_copies_in_cpp() -> None:
    fn = number(init(Store(through("self", "n"), Read(through("p", "n"))), params=(("p", REF),)),
                lambda n: 7)
    assert refused(fn) == [("a constructor that takes only an object of its own class", fn.id, None)]


def refused(*functions: FunctionDecl, **options: Any) -> list[tuple[str, FuncId | None, object]]:
    with pytest.raises(Gaps) as e:
        files(*functions, **options)
    return [(g.what, g.function, g.of) for g in e.value.found]


@pytest.mark.parametrize("name", ["std", "tpy"])
def test_a_class_with_the_name_of_a_namespace_that_all_cpp_uses(name: str) -> None:
    # Of a function or a field C++ never thinks where `::` follows.
    id = ClassId("main", name)
    made = ClassDecl(id, (), (FieldDecl(name, I32),), copyable=())
    assert (f"a class with the name {name}", None, (id, None)) in refused(
        classes=(*CLASSES, made))


def test_the_variables_of_a_class() -> None:
    mine, theirs = Global("main", "P", "new"), Global("other", "A", "n")
    text = Global("main", "P", "text")
    reads = method("sum", ("a", I32), result=I32, body=(
        Return(op("add", Read(mine), Read(theirs), checks=("overflow",))),))
    # The parameter hides the class.
    hides = method("hides", ("P", I32), body=(Store(mine, read("P")),))
    got = two_modules(reads, hides, f(Store(theirs, num(2)), ExprStmt(Read(text))), globals=(
        GlobalDecl(mine, I32, value=num(3)), GlobalDecl(theirs, I32, value=num(4)),
        GlobalDecl(text, STR, final=True, value=Literal("a\0b", STR))))
    header = got["main"].header
    # They stand in the class, before the fields; no other file declares them.
    assert ("struct P {\n    static inline int32_t new_{3};\n"
            '    static constexpr std::string_view text = "a\\000b"sv;\n\n    int32_t n{};\n') in header
    assert "extern" not in header
    assert header.index("using namespace std::string_view_literals;") < header.index("struct P {")
    assert "return ::tpy::add_check<int32_t>(P::new_, ::app::other::A::n);" in header
    assert '#include "other.hpp"' in header
    assert "::app::main::P::new_ = P;" in header
    assert "    ::app::other::A::n = 2;\n" in got["main"].code and "P::text" in got["main"].code


@pytest.mark.parametrize("t, value, cpp", [
    (I32, -2**31, "constexpr int32_t m = -2147483647 - 1;"),
    (BOOL, True, "constexpr bool m = true;"), (Float(), 0.5, "constexpr double m = 0.5;"),
    (STR, "a", 'constexpr std::string_view m = "a";'),
    (BigInt(), 3, "inline const ::tpy::BigInt m = ::tpy::BigInt(3);"),
])
def test_a_constant_of_a_class(t: Type, value: Any, cpp: str) -> None:
    m = Global("main", "P", "m")
    for final, line in ((True, cpp), (False, "inline ")):
        got = files(globals=(GlobalDecl(m, t, final, value=Literal(value, t)),))["main"].header
        assert f"    static {line}" in got


def constant(name: str, t: Type, value: Value, module: str = "main") -> GlobalDecl:
    return GlobalDecl(Global(module, None, name), t, final=True, value=value)


def test_the_constants_of_a_module() -> None:
    def of(name: str, module: str = "main") -> Read:
        return Read(Global(module, None, name))
    big, double = BigInt(), Float()
    header = files(globals=(
        # Whatever their order here, each stands behind what it reads.
        constant("LAST", I32, op("add", of("FIRST"), of("FAR", "other"), checks=("overflow",))),
        constant("FIRST", I32, num(1)),
        constant("NAME", STR, text("a")), constant("SAME", STR, of("NAME")),
        constant("R", double, Convert(of("FIRST"), double)),
        constant("HALF", double, op("truediv", of("R"), Literal(2.0, double), type=double)),
        constant("BIG", big, num(3, big)),
        # C++ cannot work these out while it compiles.
        constant("MORE", BOOL, op("lt", of("BIG"), num(5, big), type=BOOL)),
        constant("AGAIN", BOOL, op("not", of("MORE"), type=BOOL)),
        constant("WHOLE", I32, Convert(of("R"), I32, checked=True)),
        constant("SHARE", double, op("truediv", of("FIRST"), num(2), type=double)),
        constant("FAR", I32, num(4), "other"),
        GlobalDecl(Global("main", None, "changes"), I32)))["main"].header
    assert """
extern int32_t changes;

inline constexpr int32_t FIRST = 1;
inline constexpr int32_t LAST = ::tpy::add_check<int32_t>(FIRST, ::app::other::FAR);
inline constexpr std::string_view NAME = "a";
inline constexpr std::string_view SAME = NAME;
inline constexpr double R = static_cast<double>(FIRST);
inline constexpr double HALF = R / 2.0;
inline const ::tpy::BigInt BIG = ::tpy::BigInt(3);
inline const bool MORE = BIG < ::tpy::BigInt(5);
inline const bool AGAIN = !MORE;
inline const int32_t WHOLE = """ in header, header
    assert "\ninline const double SHARE = ::tpy::truediv(" in header
    assert '#include "other.hpp"' in header
    assert header.index("SHARE") < header.index("struct P {")


def _classes(**fields: tuple[FieldDecl, ...]) -> tuple[ClassDecl, ...]:
    return (*CLASSES, *(ClassDecl(ClassId("main", n), (), f, copyable=())
                        for n, f in fields.items()))


def test_a_class_stands_behind_those_whose_constants_it_names() -> None:
    # `Z` holds an `A`, which starts with a constant of `B`, which reads one of `C`.
    made = _classes(Z=(FieldDecl("a", ClassType(ClassId("main", "A"))),), A=(
        FieldDecl("n", I32, Read(Global("main", "B", "K"))),), B=(), C=())
    header = files(classes=made, globals=(
        GlobalDecl(Global("main", "B", "K"), I32, final=True, value=Read(Global("main", "C", "K"))),
        GlobalDecl(Global("main", "C", "K"), I32, final=True, value=num(7))))["main"].header
    at = [header.index(f"struct {n} {{") for n in "CBAZ"]
    assert at == sorted(at) and "    int32_t n{B::K};" in header


def test_classes_that_need_each_other_first_are_refused() -> None:
    k = Global("main", "Z", "K")
    made = _classes(Z=(FieldDecl("a", ClassType(ClassId("main", "A"))),),
                    A=(FieldDecl("n", I32, Read(k)),))
    assert refused(classes=made, globals=(GlobalDecl(k, I32, final=True, value=num(7)),)) == [(
        "two classes that each need the other one first, Z and A,", None,
        (ClassId("main", "A"), None))]


def _defaults(**given: Value | None) -> tuple[ParamDecl, ...]:
    """Parameters of the type `int32`, each with its default."""
    return tuple(ParamDecl(n, I32, default=v) for n, v in given.items())


K = Global("main", None, "K")
OF_P = Global("main", "P", "K")
NAMED = (GlobalDecl(K, I32, final=True, value=num(7)),
         GlobalDecl(OF_P, I32, final=True, value=num(8)))


@pytest.mark.parametrize("given, text", [
    ({"a": num(1), "b": Read(K)}, "int32_t a = 1, int32_t b = K"),
    # One of a class is known behind the classes.
    ({"a": Read(OF_P)}, "int32_t a = P::K"),
    # C++ has none before a parameter without one, and the parameters hide the names outside.
    ({"a": num(1), "b": None, "c": num(2)}, "int32_t a, int32_t b, int32_t c = 2"),
    ({"K": None, "b": Read(K)}, "int32_t K, int32_t b = ::app::main::K"),
])
def test_defaults_of_parameters(given: dict[str, Value | None], text: str) -> None:
    fn = replace(f(Return(num(1)), result=I32), params=_defaults(**given))
    got = files(fn, globals=NAMED)["main"]
    assert f"int32_t f({text});" in got.header
    assert "=" not in got.code[got.code.index("int32_t f("):].split("{")[0]


def _method(cls: str, name: str, *params: ParamDecl) -> FunctionDecl:
    fn = method(name, cls=ClassId("main", cls), body=())
    return replace(fn, params=(*fn.params, *params))


def test_a_default_of_a_method_that_names_a_class() -> None:
    # `A` stands behind `B` for the default of its method. `Z` and `Y` name each other's: the
    # first of them is declared without.
    of = {n: Global("main", n, "K") for n in "ABZY"}
    made = _classes(A=(), B=(), Z=(), Y=())
    consts = tuple(GlobalDecl(g, I32, final=True, value=num(7)) for g in of.values())
    a = _method("A", "am", *_defaults(own=Read(of["A"]), other=Read(of["B"])))
    header = files(a, classes=made, globals=consts)["main"].header
    assert header.index("struct B {") < header.index("struct A {")
    assert "void am(int32_t own = A::K, int32_t other = B::K);" in header
    z = _method("Z", "zm", *_defaults(k=Read(of["Y"])))
    y = _method("Y", "ym", *_defaults(k=Read(of["Z"])))
    header = files(a, z, y, classes=made, globals=consts)["main"].header
    assert "void zm(int32_t k);" in header and "void ym(int32_t k = Z::K);" in header
    # That is nothing to `A`, whose default stays.
    assert "void am(int32_t own = A::K, int32_t other = B::K);" in header
    # `Z` holds a `Y`: of these two only that counts.
    held = _classes(A=(), B=(), Z=(FieldDecl("y", ClassType(ClassId("main", "Y"))),), Y=())
    header = files(a, z, y, classes=held, globals=consts)["main"].header
    assert "void zm(int32_t k = Y::K);" in header and "void ym(int32_t k);" in header
    assert header.index("struct Y {") < header.index("struct Z {")


@pytest.mark.parametrize("given, taken", [
    (REF, "P& o"), (LOOK, "const P& o"), (OBJ, "P&& o")], ids=["P", "readonly", "Own"])
@pytest.mark.parametrize("defaults, text", [
    # C++ would copy an object with one that it can call with the object alone.
    (_defaults(n=num(3), m=Read(K)), "int32_t n, int32_t m"),
    (_defaults(n=None, m=Read(K)), "int32_t n, int32_t m = K"),
])
def test_a_constructor_that_is_given_an_object_of_its_class(
        defaults: tuple[ParamDecl, ...], text: str, given: Type, taken: str) -> None:
    fn = init(params=(("o", given),))
    fn = replace(fn, params=(*fn.params, *defaults))
    header = files(fn, globals=NAMED[:1])["main"].header
    assert f"explicit P({taken}, {text});" in header


def test_no_header_includes_another_one_for_a_default_that_leads_back() -> None:
    # Each names a constant of the other, and nothing else of it.
    theirs = Global("other", None, "K")
    consts = (NAMED[0], GlobalDecl(theirs, I32, final=True, value=num(9)))
    mine = replace(f(result=UNIT), params=_defaults(n=Read(theirs)))
    back = FunctionDecl(FuncId("other", None, "back"), _defaults(n=Read(K)), UNIT, (),
                        may_interrupt=False)
    got = files(mine, globals=consts)
    assert '#include "other.hpp"' in got["main"].header
    assert "void f(int32_t n = ::app::other::K);" in got["main"].header
    got = files(mine, back, globals=consts)
    assert "void f(int32_t n);" in got["main"].header
    assert "void back(int32_t n);" in got["other"].header
    assert "#include \"other" not in got["main"].header


def test_a_constant_that_reads_a_variable_of_a_class_is_no_constexpr() -> None:
    n = Global("main", "P", "n0")
    header = files(globals=(GlobalDecl(n, I32, value=num(3)), GlobalDecl(
        Global("main", "P", "m"), I32, final=True, value=Read(n))))["main"].header
    assert "    static inline const int32_t m = P::n0;\n" in header


def test_a_text_that_no_file_can_hold_is_refused_at_its_variable() -> None:
    m = Global("main", "P", "m")
    assert refused(globals=(GlobalDecl(m, STR, value=text("\udcab")),)) == [
        ("a text with half a character in it", None, (P, "m"))]


@pytest.mark.parametrize("final, given", [(True, "std::string(P::m)"), (False, "P::m")])
def test_a_constant_text_is_a_view(final: bool, given: str) -> None:
    # A new text is made of it only where one is due, and there C++ has to be told.
    m = Global("main", "P", "m")
    fn = func("f", result=STR, body=(Return(Read(m)),))
    got = files(fn, globals=(GlobalDecl(m, STR, final, value=text("a")),))["main"].code
    assert f"return {given};" in got


def test_a_member_that_hides_the_class_of_another() -> None:
    # `R: R` and `at: P` beside a class variable `P`: C++ would take the names for the members.
    outer = ClassId("main", "O")
    classes = (*CLASSES, ClassDecl(outer, (), (
        FieldDecl("R", ClassType(R)), FieldDecl("at", OBJ), FieldDecl("r", ClassType(R))),
        copyable=()))
    p = Global("main", "O", "P")
    header = files(classes=classes, globals=(GlobalDecl(p, I32, value=num(3)),))["main"].header
    assert "    ::app::main::R R;\n    ::app::main::P at;\n    ::app::main::R r;\n" in header


def test_a_placeholder_makes_no_default() -> None:
    fields = (FieldDecl("n", I32), FieldDecl("m", STR, text("a")), FieldDecl("k", I32, num(3)),
              FieldDecl("r", ClassType(R)))
    header = files(classes=(replace(CLASSES[0], fields=fields), *CLASSES[1:]))["main"].header
    assert ("    explicit P(::tpy::Placeholder) : m{}, k{}, r(::tpy::Placeholder{}) {}\n"
            in header)


def test_a_special_method_keeps_its_name() -> None:
    same = method("__eq__", ("other", LOOK), result=BOOL, readonly=True, body=(
        Return(Literal(True, BOOL)),))
    # Two methods that differ in what they may do with the object alone.
    gives = tuple(replace(method("__getitem__", ("k", I32), result=t, readonly=t.readonly, body=(
        Return(read("self")),)), id=FuncId("main", "P", "__getitem__", k))
        for k, t in enumerate((REF, LOOK)))
    named = method("__mine")
    fn = f(ExprStmt(run(same, read("p"), read("p"))), ExprStmt(run(gives[0], read("p"), num(1))),
           ExprStmt(run(named, read("p"))), params=(("p", REF),))
    got = files(same, *gives, named, fn)["main"]
    assert "    bool __eq__(const P& other) const;\n    P& __getitem__(int32_t k);\n" \
        "    const P& __getitem__(int32_t k) const;\n" in got.header
    assert "p.__eq__(p);" in got.code and "p.__getitem__(1);" in got.code
    assert "py__mine();" in got.header and "p.py__mine();" in got.code


def test_a_member_of_a_name_that_is_taken_in_cpp() -> None:
    # Each class is told, also with the same words.
    odd = tuple(replace(c, fields=(*c.fields, FieldDecl(c.id.name, I32))) for c in CLASSES[:2])
    assert refused(classes=(*odd, *CLASSES[2:])) == [
        ("a field with the name of its class", None, (c.id, c.id.name)) for c in odd]
    named = GlobalDecl(Global("main", "P", "P"), I32, value=num(1))
    assert refused(globals=(named,)) == [
        ("a variable of a class with the name of the class", None, (P, "P"))]
    for name, what in (("P", "its class"), ("n", "a field")):
        fn = method(name)
        assert refused(fn) == [(f"a method with the name of {what}", fn.id, None)]


def test_a_method_and_a_function_that_take_the_same_types() -> None:
    fn = func("bump", ("p", REF), body=())
    header = files(method("bump"), fn)["main"].header
    assert "    void bump();\n" in header and "\nvoid bump(P& p);\n" in header
    # Two methods of one class are no better than two functions.
    again = replace(method("bump"), id=replace(method("bump").id, overload=1))
    assert refused(method("bump"), again) == [
        ("a second function bump that takes the same types", again.id, None)]


def test_no_name_of_the_output_is_given_twice() -> None:
    # The 1st object of `x1` and the 11th of `x`; and a parameter of the name `__param_x0`.
    stmts, slots = [], {}
    for k, name in enumerate(["x1", *["x"] * 11, "param_x"]):
        stmts.append(Store(Local(name), lend(f"h{k}")))
    fn = f(*stmts, params=(("x0", STR),), hidden=tuple(f"h{k}" for k in range(13)),
           x1=REF, x=REF, param_x=REF)
    first = {s.place.name: s for s in reversed(fn.statements) if isinstance(s, Store)
             and isinstance(s.place, Local)}
    slots = {name: at(s, 20) for name, s in first.items()}
    saves = {}
    for k, s in enumerate(fn.statements):
        assert isinstance(s, Store) and isinstance(s.value, Block)
        slots[f"h{k}"] = at(s, k)
        saves[s.number] = Saves(((s.value.number or 0, Keep.OBJECT),), True)
    r = result(fn, saves, slots)
    r = replace(r, storage=Table("storage", {"x0": Storage.OWN}))
    code = files(fn, results={fn.id: r})["main"].code
    names = re.findall(r"P (__\w+) = P", code)
    assert names == ["__x10", *(f"__x{k}" for k in range(10)), "__x11", "__param_x1"]


@pytest.mark.parametrize("t, cpp", [
    (STR, "std::string"), (Bytes(), "::tpy::Bytes"), (BigInt(), "::tpy::BigInt")])
def test_what_is_saved_goes_on_to_where_it_is_stored(t: Type, cpp: str) -> None:
    fn = f(Store(Global("main", None, "g"), read("p")), Return(read("p")), params=(("p", t),),
           result=t)
    saves = {s.number: Saves((((s.value and s.value.number) or 0, Keep.OWN),))
             for s in fn.statements if isinstance(s, (Store, Return))}
    text = "\n".join(body(fn, saves, globals=(GlobalDecl(Global("main", None, "g"), t),)))
    assert re.search(rf"{cpp} __s0 = .*;\n    g = std::move\(__s0\);", text), text
    assert "return std::move(__s1);" in text


def test_a_field_is_moved_where_the_analysis_says_so() -> None:
    own = Read(Field(Local("r"), "name"))
    new = Store(Local("r"), call(R_INIT.id, read("s"), new=True))
    for yes, text_ in ((True, "std::move(r.name)"), (False, "r.name")):
        fn = f(new, Store(Global("main", None, "g"), own), Return(own), params=(("s", STR),),
               result=STR, r=ClassType(R))
        r = result(fn, slots={"r": Slot(BodyId(), 0, fn.statements[0].number or 0, starts=True)})
        r = replace(r, moves=Table("moves", {n: yes for _, n in reads_given(fn)}))
        code = files(fn, results={fn.id: r},
                     globals=(GlobalDecl(Global("main", None, "g"), STR),))["main"].code
        assert f"    g = {text_};\n    return {text_};\n" in code


def test_the_first_values_of_a_constructor_need_an_answer() -> None:
    fn = number(init(Store(through("self", "name"), read("name")), params=(("name", STR),), cls=R))
    r = result(fn)
    assert "    : name(name) {}" in files(fn, results={fn.id: r})["main"].header
    with pytest.raises(MissingAnswer, match="no answer in moves"):
        files(fn, results={fn.id: replace(r, moves=Table("moves"))})


def test_what_is_saved_for_a_call_of_the_program_stays_where_it_is() -> None:
    fn = f(ExprStmt(call(R_INIT.id, read("p"), new=True)), params=(("p", STR),))
    [arg] = [n for n in walk(fn.statements) if isinstance(n, Read)]
    assert body(fn, {fn.statements[0].number: Saves(((arg.number or 0, Keep.OWN),))}) == [
        "{", "    std::string __s0 = std::string(p);", "    (void)(R(__s0));", "}"]


def test_an_object_that_steps_inside_a_value_give() -> None:
    steps = Block((ExprStmt(call(SAME.id, read("p"), gives=REF)),), read("p"))
    params = (("p", REF),)
    what = "a macro call that runs statements and then gives an object is not"
    with pytest.raises(Gaps, match=what) as e:
        body(f(ExprStmt(call(SAME.id, steps, gives=REF)), params=params))
    assert [g.line for g in e.value.found] == [1]
    # As a statement they are statements.
    assert body(f(Return(steps), params=params, result=REF)) == [
        "::app::main::same(p);", "return p;"]


def test_the_object_itself_is_named() -> None:
    fn = f(make("p"), Store(Field(Local("p"), "n"), of("p")),
           ExprStmt(run(BUMP, borrow("p"), of("p"))),
           ExprStmt(call(SAME.id, borrow("p"), gives=REF)),
           Store(through_call(), num(3)),
           Return(Move(Local("p"))), result=OBJ, p=OBJ)
    assert body(fn, slots={"p": at(fn.statements[0])}) == [
        "P p = P(1);", "p.n = p.n;", "p.bump(p.n);", "::app::main::same(p);",
        "::app::main::same(p).n = 3;", "return p;"]


def through_call() -> Field:
    return Field(Pointee(call(SAME.id, borrow("p"), gives=REF)), "n")


def test_names_for_one_object() -> None:
    fn = f(make("p"), Store(Local("q"), borrow("p")), Store(Local("r"), borrow("p")),
           Store(Local("r"), read("q")), Store(through("r", "n"), Read(through("q", "n"))),
           ExprStmt(run(BUMP, read("r"), num(1))),
           ExprStmt(call(SAME.id, read("r"), gives=REF)),
           Store(Local("z"), read("r")), Store(Local("z"), read("z")),
           p=OBJ, q=REF, r=REF, z=LOOK)
    first, second, third = fn.statements[:3]
    slots = {"p": at(first), "q": at(second), "r": at(third), "z": at(fn.statements[7])}
    # One that has two objects one after the other has to be a pointer.
    assert body(fn, slots=slots) == [
        "P p = P(1);", "P& q = p;", "P* r = &p;", "r = &q;", "r->n = q.n;", "r->bump(1);",
        "::app::main::same(*r);", "const P* z = r;", "z = z;"]
    fn = f(If(read("b"), (Store(Local("q"), read("p")),)), params=(("b", BOOL), ("p", REF)),
           q=REF)
    # So has one that is declared before it has one.
    assert body(fn, slots={"q": at(fn.statements[0], starts=False)}) == [
        "P* q;", "if (b) {", "    q = &p;", "}"]


def test_what_is_handed_over() -> None:
    def gives(v: Value, *before: Stmt, **locals: Type) -> FunctionDecl:
        return f(*before, Return(v), result=OBJ, params=(("o", OBJ), ("p", REF)), **locals)

    assert body(gives(Move(Local("o")))) == ["return o;"]
    assert body(gives(new())) == ["return P(1);"]
    assert body(gives(Copy(read("p")))) == ["return P(p);"]
    assert body(gives(Copy(borrow("o")))) == ["return P(o);"]
    assert body(gives(Move(Pointee(read("p"))))) == ["return std::move(p);"]
    assert body(gives(call(ON.id, Move(Local("o")), gives=OBJ))) == [
        "return ::app::main::on(std::move(o));"]
    fn = gives(Move(Pointee(read("q"))), Store(Local("q"), read("p")), Store(Local("q"), read("p")),
               q=REF)
    assert body(fn, slots={"q": at(fn.statements[0])})[-1] == "return std::move(*q);"


def test_a_new_object_that_is_gone_with_its_statement() -> None:
    def alone(v: Value) -> list[str]:
        fn = f(ExprStmt(v), hidden=("h",))
        blocks = [n for n in walk(fn.statements) if isinstance(n, Block)]
        return body(fn, slots={"h": inside(b) for b in blocks})

    # C++ lends it only for reading.
    assert alone(call(SAME.id, lend(), gives=REF)) == [
        "::app::main::same(::tpy::as_mut_lvalue(P(1)));"]
    assert alone(call(SEES.id, lend(), gives=LOOK)) == ["::app::main::sees(P(1));"]
    assert alone(run(BUMP, lend(), num(2))) == ["P(1).bump(2);"]
    fn = f(Store(Field(Pointee(lend()), "n"), num(2)), hidden=("h",))
    block = next(n for n in walk(fn.statements) if isinstance(n, Block))
    assert body(fn, slots={"h": inside(block)}) == ["::tpy::as_mut_lvalue(P(1)).n = 2;"]


BYTES_, BIG = Bytes(), BigInt()
ONE = func("one", ("n", I32), result=I32, body=(Return(read("n")),))


@pytest.mark.parametrize("t, gives, given, cpp", [
    (I32, OBJ, lambda x: new(x), "P(x)"),
    (I32, OBJ, lambda x: new(call(ONE.id, x, gives=I32)), "P(::app::main::one(x))"),
    (STR, ClassType(R), lambda x: call(R_INIT.id, x, new=True), "R(x)"),
    (STR, STR, lambda x: x, "std::string(x)"),
    (BYTES_, BYTES_, lambda x: x, "::tpy::Bytes(x)"),
    (I32, BIG, lambda x: Convert(x, BIG, checked=False), "::tpy::BigInt(x)"),
    (OBJ, OBJ, lambda x: Copy(borrow("x")), "P(x)"),
    (OBJ, OBJ, lambda x: Copy(call(SEES.id, borrow("x"), gives=LOOK)), "P(::app::main::sees(x))"),
], ids=["number", "call", "text", "own text", "own bytes", "int", "copy", "copy of a call"])
def test_a_new_object_is_no_declaration(t: Type, gives: Type, given: Callable[[Value], Value],
                                        cpp: str) -> None:
    """`P(x);` declares a variable `x`, wherever it is a statement."""
    v = given(read("x"))
    takes = func("takes", ("v", gives), body=())
    steps = Block((Store(Local("y"), num(1)),), v)
    fn = f(ExprStmt(call(takes.id, steps, gives=UNIT)), params=(("x", t),), y=I32)
    [store] = [n for n in walk(fn.statements) if isinstance(n, Store)]
    assert body(fn, slots={"y": at(store)}, more=(takes, ONE)) == [
        f"::app::main::takes(({{ int32_t y = 1; ({cpp}); }}));"]


def test_a_new_object_that_nobody_takes_is_no_declaration() -> None:
    assert body(f(ExprStmt(new(read("n"))), params=(("n", I32),))) == ["(void)(P(n));"]


def test_a_new_object_that_lives_on() -> None:
    fn = f(Store(Local("q"), lend()), Store(Local("q"), lend("i")), ExprStmt(read("q")),
           q=REF, hidden=("h", "i"))
    a, b = (s.value.body[0] for s in fn.statements[:2])
    slots = {"q": at(fn.statements[0], 1), "h": at(a), "i": at(b)}
    saves = {s.number: Saves(((s.value.number, Keep.OBJECT),), True) for s in fn.statements[:2]}
    assert body(fn, saves, slots=slots)[:4] == [
        "P __q0 = P(1);", "P* q = &__q0;", "P __q1 = P(1);", "q = &__q1;"]
    # Nothing is worked out here: without that answer the object would be gone.
    with pytest.raises(ValueError, match="ends with the statement"):
        body(fn, slots=slots)


def test_an_object_that_may_not_be_made() -> None:
    made = Store(Local("q"), lend())
    fn = f(Store(Local("q"), read("p")), If(read("b"), (made,)),
           Return(Move(Pointee(read("q")))), result=OBJ, params=(("p", REF), ("b", BOOL)),
           q=REF, hidden=("h",))
    slots = {"q": at(fn.statements[0]),
             "h": at(fn.statements[0], 1, starts=False, optional=True)}
    assert body(fn, slots=slots) == [
        "P* q = &p;", "std::optional<P> __q0;", "if (b) {",
        "    q = &*::tpy::slot_write(__q0, P(1));", "}", "return std::move(*q);"]
    fn = f(If(read("b"), (make("z"),)), Store(Field(Local("z"), "n"), of("z")),
           ExprStmt(call(SAME.id, borrow("z"), gives=REF)),
           ExprStmt(run(BUMP, borrow("z"), num(1))),
           Return(Move(Local("z"))), result=OBJ, params=(("b", BOOL),), z=OBJ)
    assert body(fn, slots={"z": at(fn.statements[0], starts=False, optional=True)}) == [
        "std::optional<P> z;", "if (b) {", "    ::tpy::slot_write(z, P(1));", "}", "z->n = z->n;",
        "::app::main::same(*z);", "z->bump(1);", "return std::move(*z);"]


def test_what_runs_before_the_rest_of_a_statement() -> None:
    two = func("two", ("a", REF), ("b", LOOK), result=REF, body=(Return(read("a")),))
    both = call(two.id, call(SAME.id, lend(), gives=REF), call(SEES.id, lend("i"), gives=LOOK),
                gives=REF)

    def saves(fn: FunctionDecl, in_body: bool) -> dict[int | None, Saves]:
        found = [n for n in walk(fn.statements) if isinstance(n, (Block, Call))
                 and isinstance(getattr(n, "type", REF), Ref) and n.number is not None
                 and not (isinstance(n, Call) and n.target.func == two.id)]
        return {fn.statements[0].number: Saves(tuple(
            (n.number or 0, Keep.OBJECT if isinstance(n, Block) else Keep.REF) for n in found),
            in_body)}

    early = ["P __s0 = P(1);", "P& __s1 = ::app::main::same(__s0);", "P __s2 = P(1);",
             "const P& __s3 = ::app::main::sees(__s2);"]
    fn = f(ExprStmt(both), hidden=("h", "i"))
    slots = {name: at(fn.statements[0]) for name in ("h", "i")}
    # They go with the statement.
    assert body(fn, saves(fn, False), (two,), slots) == [
        "{", *(f"    {line}" for line in early), "    ::app::main::two(__s1, __s3);", "}"]
    # They stay as long as what is around the statement: `q` is one of them.
    fn = f(Store(Local("q"), both), ExprStmt(read("q")), q=REF, hidden=("h", "i"))
    slots = {name: at(fn.statements[0]) for name in ("h", "i")} | {"q": at(fn.statements[0], 2)}
    assert body(fn, saves(fn, True), (two,), slots)[:5] == [
        "P __q0 = P(1);", "P& __s0 = ::app::main::same(__q0);", "P __q1 = P(1);",
        "const P& __s1 = ::app::main::sees(__q1);", "P& q = ::app::main::two(__s0, __s1);"]


def test_what_is_saved_of_a_place_runs_once() -> None:
    """`same(p.me()).n = 1`"""
    me = method("me", result=REF, body=(Return(read("self")),))
    fn = f(Store(Field(Pointee(call(SAME.id, run(me, read("p")), gives=REF)), "n"), num(1)),
           params=(("p", REF),))
    first = next(n for n in walk(fn.statements) if isinstance(n, Call) and n.target.func == me.id)
    saves = {fn.statements[0].number: Saves(((first.number or 0, Keep.REF),))}
    assert body(fn, saves, (me,)) == [
        "{", "    P& __s0 = p.me();", "    ::app::main::same(__s0).n = 1;", "}"]


def test_a_saved_object_is_handed_over() -> None:
    fn = f(ExprStmt(call(ON.id, new(), gives=OBJ)))
    v = next(n for n in walk(fn.statements) if isinstance(n, Call) and n.target.new)
    saves = {fn.statements[0].number: Saves(((v.number or 0, Keep.OBJECT),))}
    assert body(fn, saves) == [
        "{", "    P __s0 = P(1);", "    ::app::main::on(std::move(__s0));", "}"]


def test_variables_of_a_module() -> None:
    g = Global("main", None, "g")
    code = number(replace(func("__init__", body=(
        Store(g, lend()), Store(Field(Pointee(Read(g)), "n"), num(2)),
        ExprStmt(run(BUMP, Read(g), num(1))), ExprStmt(call(SAME.id, Read(g), gives=REF)),
        Store(g, call(SAME.id, Read(g), gives=REF)))), locals=(LocalDecl("h", OBJ, HIDDEN),)))
    first = code.statements[0]
    assert isinstance(first, Store) and isinstance(first.value, Block)
    r = result(code, {first.number: Saves(((first.value.number or 0, Keep.OBJECT),), True)},
               {"h": at(first.value.body[0], static=True)})
    got = files(code=code, results={code.id: r}, globals=(GlobalDecl(g, REF),))["main"]
    assert "extern P* g;" in got.header and "\nP* g{};\n" in got.code
    assert """
    static P __g0 = P(1);
    g = &__g0;
    g->n = 2;
    g->bump(1);
    ::app::main::same(*g);
    g = &::app::main::same(*g);
}
""" in got.code


def test_a_place_of_a_loop_that_is_there_for_good() -> None:
    g = Global("main", None, "g")
    loop = While(op("lt", num(0), num(1), type=BOOL), (Store(g, lend()),))
    code = number(replace(func("__init__", body=(loop,)), locals=(LocalDecl("h", OBJ, HIDDEN),)))
    [store] = [s for s in walk(code.statements) if isinstance(s, Store) and s.place == g]
    slot = replace(at(store, optional=True, static=True), starts=False)
    r = result(code, slots={"h": replace(slot, body=BodyId(code.statements[0].number))})
    got = files(code=code, results={code.id: r}, globals=(GlobalDecl(g, REF),))["main"]
    assert """
        static std::optional<P> __g0;
        g = &*::tpy::slot_write(__g0, P(1));
    }
""" in got.code


def test_a_name_that_is_hidden_is_written_in_full() -> None:
    """In a class its fields and methods hide what the module has, in a function its
    parameters and variables do."""
    c, g = ClassId("main", "C"), Global("main", None, "g")
    cls = ClassDecl(c, (), (FieldDecl("P", I32), FieldDecl("n", I32)), copyable=())
    make_ = init(Store(through("self", "P"), Read(g)),
                 Store(through("self", "n"), Read(Field(Pointee(lend()), "n"))), cls=c)
    make_ = number(replace(make_, locals=(LocalDecl("h", OBJ, HIDDEN),)))
    block = next(n for n in walk(make_.statements) if isinstance(n, Block))
    named = method("g", ("p", REF), cls=c, result=REF, body=(Return(read("p")),))
    fn = func("f", ("P", I32), ("p", REF), result=OBJ, body=(Return(Copy(read("p"))),))
    plain = func("h", ("p", REF), result=OBJ, body=(Return(Copy(read("p"))),))
    got = files(make_, named, fn, plain, classes=(*CLASSES, cls), globals=(GlobalDecl(g, I32),),
                results={make_.id: result(make_, slots={"h": inside(block)})})["main"]
    assert "::app::main::P& g(::app::main::P& p);" in got.header
    assert "inline ::app::main::P& C::g(::app::main::P& p) {" in got.header
    assert ("inline C::C()\n    : P(::app::main::g), n(::app::main::P(1).n) {}") in got.header
    assert "::app::main::P f(int32_t P, ::app::main::P& p) {" in got.code
    assert "\nP h(P& p) {\n    return P(p);" in got.code


def two_modules(*functions: FunctionDecl, **options: Any) -> dict[str, Sources]:
    """`A` of the module `other` and `B` of `third`, each with a number."""
    classes = tuple(ClassDecl(c, (), (FieldDecl("n", I32),), copyable=()) for c in (A, B))
    inits = (init(Store(through("self", "n"), num(1)), cls=c) for c in (A, B))
    return files(*map(number, inits), *functions, classes=(*CLASSES, *classes), **options)


A, B = ClassId("other", "A"), ClassId("third", "B")


def test_the_header_of_another_module() -> None:
    eat = method("eat", ("b", Ref(ClassType(B))), cls=A, result=I32,
                 body=(Return(Read(through("b", "n"))),))
    # No name of `third` stands here, only a value of its type.
    calls = f(ExprStmt(Read(Field(Pointee(call(FuncId("other", None, "that"), gives=Ref(
        ClassType(B)))), "n"))))
    v = Global("other", None, "v")
    that = replace(func("that", result=Ref(ClassType(B)), body=(Return(Read(v)),)),
                   id=FuncId("other", None, "that"))
    got = two_modules(eat, that, calls, globals=(GlobalDecl(v, Ref(ClassType(B))),))
    assert '#include <tpy/tpy.hpp>\n#include "third.hpp"\n' in got["other"].header
    assert "extern ::app::third::B* v;" in got["other"].header
    assert "    int32_t eat(::app::third::B& b);" in got["other"].header
    assert "inline int32_t A::eat(::app::third::B& b) {" in got["other"].header
    assert "#include \"" not in got["third"].header
    assert '#include "main.hpp"\n#include "other.hpp"\n#include "third.hpp"\n' in got["main"].code


def test_headers_that_would_include_each_other() -> None:
    a, b = (method("eat", ("x", Ref(ClassType(seen))), cls=cls,
                   body=(ExprStmt(Read(through("x", "n"))),)) for cls, seen in ((A, B), (B, A)))
    got = two_modules(a, b)
    for name, other, cls, seen in (("other", "third", "A", "B"), ("third", "other", "B", "A")):
        header, code = got[name].header, got[name].code
        assert "#include \"" not in header and "inline" not in header
        assert f"namespace app::{other} {{\nstruct {seen};\n}}\n\nnamespace app::{name}" in header
        assert f'#include "{name}.hpp"\n#include "{other}.hpp"\n' in code
        assert f"\n{cls}::{cls}()\n    : n(1) {{}}\n" in code
        assert f"void {cls}::eat(::app::{other}::{seen}& " in code


def test_the_header_can_have_texts_as_the_bodies_need_them() -> None:
    say = FunctionDecl(FuncId("other", None, "say"), (ParamDecl("s", STR),), UNIT, NativeFunction(
        Effects(), {"cpp": Binding(BindingKind.TEMPLATE, "cout << {0}")}), may_interrupt=False)
    for fn, where in ((method("start", body=(ExprStmt(run(say, text("x"))),)), "header"),
                      (func("start", body=(ExprStmt(run(say, text("x"))),)), "code")):
        got = files(say, fn)["main"]
        assert [k for k in ("header", "code")
                if "\nusing namespace std::string_view_literals;\n" in getattr(got, k)] == [where]


def test_a_variable_of_a_module_needs_the_header_of_its_class() -> None:
    v = Global("other", None, "v")
    got = two_modules(globals=(GlobalDecl(v, Ref(ClassType(B))),))
    assert '#include "third.hpp"\n' in got["other"].header


def test_methods_of_one_name_in_two_classes_are_two_functions() -> None:
    got = files(method("clear"), method("clear", cls=R))["main"].header
    assert "inline void P::clear() {\n}" in got and "inline void R::clear() {\n}" in got


@pytest.mark.parametrize("optional, static", [(True, False), (False, True)])
def test_only_an_object_has_such_a_place(optional: bool, static: bool) -> None:
    fn = f(Store(Local("x"), num(1)), x=I32)
    slot = at(fn.statements[0], optional=optional, static=static)
    with pytest.raises(Gaps, match="the variable x, which is static or starts empty, is not"):
        body(fn, slots={"x": slot})


def test_a_class_with_more_than_plain_objects_has_no_cpp() -> None:
    value = replace(CLASSES[0], value=True)
    with pytest.raises(Gaps, match="the type P is not supported yet"):
        files(classes=(value, CLASSES[1]))


def in_another(cls: ClassId, at: int, *field: str) -> tuple[ClassDecl, ...]:
    """The classes with more fields in one of them, each with an object of `cls`."""
    more = tuple(FieldDecl(x, ClassType(cls)) for x in field)
    return tuple(replace(c, fields=(*c.fields, *more)) if k == at else c
                 for k, c in enumerate(CLASSES))


def test_an_object_in_an_object() -> None:
    r = call(R_INIT.id, text("x"), new=True)
    start = init(Store(through("self", "n"), read("n")), Store(through("self", "r"), r),
                 params=(("n", I32),))
    name = Field(Field(Local("p"), "r"), "name")
    named = func("named", ("r", Ref(ClassType(R))), result=STR, body=(
        Return(Read(through("r", "name"))),))
    fn = f(make("p"), Store(name, text("y")), Store(Field(Local("p"), "r"), r),
           ExprStmt(run(named, Borrow(Field(Local("p"), "r")))),
           ExprStmt(run(named, Borrow(Field(Pointee(lend()), "r")))),
           Return(Move(Field(Pointee(lend("k")), "r"))), result=ClassType(R), p=OBJ,
           hidden=("h", "k"))
    new_h, new_k = (n for n in walk(fn.statements) if isinstance(n, Block))
    slots = {"p": at(fn.statements[0]), "h": inside(new_h), "k": inside(new_k)}
    got = files(start, named, fn, classes=in_another(R, 0, "r"),
                results={fn.id: result(fn, slots=slots)})["main"]
    # The class of the field comes first, though it stands after the other one.
    assert """struct R {
    std::string name;
""" in got.header and got.header.index("struct R {") < got.header.index("struct P {")
    assert "    int32_t n{};\n    R r;\n" in got.header
    assert "    : n(n), r(R(\"x\")) {}" in got.header
    assert """
    P p = P(1);
    p.r.name = "y";
    p.r = R("x");
    ::app::main::named(p.r);
    ::app::main::named(::tpy::as_mut_lvalue(P(1).r));
    return std::move(P(1).r);
""" in got.code


def test_an_object_that_a_field_gets_late() -> None:
    """It starts as a placeholder, in the order of the fields. Every class can be one."""
    r = call(R_INIT.id, text("x"), new=True)
    # The answers give the first store alone, and nothing stores `u`.
    start = number(init(Store(through("self", "s"), r), Store(through("self", "r"), r)))
    answer = replace(result(start), leading=(start.statements[0].number,))
    got = files(start, classes=in_another(R, 0, "u", "s", "r"), results={start.id: answer})["main"]
    assert "    : u(::tpy::Placeholder{}), s(R(\"x\")), r(::tpy::Placeholder{}) {\n" \
        "    this->r = R(\"x\");\n}" in got.header
    assert "    explicit P();\n    explicit P(::tpy::Placeholder) : u(::tpy::Placeholder{}), " \
        "s(::tpy::Placeholder{}), r(::tpy::Placeholder{}) {}\n" in got.header
    assert "    R u;\n    R s;\n    R r;\n" in got.header
    assert "    std::string name;\n\n    explicit R(std::string_view name);\n" \
        "    explicit R(::tpy::Placeholder) {}\n" in got.header


def test_every_number_in_a_field_begins_as_nothing() -> None:
    """The constructor for a placeholder sets none. A text has a value without that."""
    types = {"a": FixedInt(8), "b": Float(64), "c": BOOL, "d": STR, "e": BigInt()}
    cls = replace(CLASSES[0], fields=(*CLASSES[0].fields, *(
        FieldDecl(name, t) for name, t in types.items())))
    start = init(*(Store(through("self", name), read(name)) for name in types),
                 params=tuple(types.items()))
    got = files(start, classes=(cls, CLASSES[1]))["main"].header
    assert """struct P {
    int32_t n{};
    int8_t a{};
    double b{};
    bool c{};
    std::string d;
    ::tpy::BigInt e;
""" in got


def test_the_header_of_a_class_in_a_field() -> None:
    # Nothing in the module names that class but the field.
    held = ClassDecl(A, (), (FieldDecl("n", I32), FieldDecl("b", ClassType(B))), copyable=())
    other = ClassDecl(B, (), (FieldDecl("n", I32),), copyable=())
    inits = (init(Store(through("self", "n"), num(1)), cls=c) for c in (A, B))
    got = files(*map(number, inits), classes=(*CLASSES, held, other))
    assert '#include <tpy/tpy.hpp>\n#include "third.hpp"\n' in got["other"].header
    assert '#include "' not in got["third"].header


def test_what_is_saved_for_a_view_of_a_field() -> None:
    """C++ copies what `({ .. })` gives, and the view would look at the copy."""
    named = Ref(ClassType(R))
    itself = func("itself", ("r", named), result=named, body=(Return(read("r")),))
    fn = f(Store(Local("s"), Read(Field(Pointee(call(itself.id, read("r"), gives=named)), "name"))),
           params=(("r", named),), s=STR)
    [store] = fn.statements
    [given] = [n for n in walk(store) if isinstance(n, Read) and n.place == Local("r")]
    saves = Saves(((given.number or 0, Keep.REF),), in_body=True)
    r = result(fn, {store.number: saves}, {"s": at(store)})
    r.storage.put("s", Storage.VIEW)
    code = files(itself, fn, results={fn.id: r})["main"].code
    assert """
    R& __s0 = r;
    std::string_view s = ::app::main::itself(__s0).name;
""" in code
