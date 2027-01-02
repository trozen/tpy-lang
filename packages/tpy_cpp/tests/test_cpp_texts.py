"""The C++ of texts and bytes, with the answers from the analysis written by hand."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from itertools import zip_longest
from typing import Any

import pytest

from thir_samples import (
    BUILTINS, I32, UNIT, VIEWS, call, func, is_kept, named, named_views, num, read,
    reads_given,
)
from tpy_cpp import Home, print_program
from tpy_mir import (
    BodyId, Gaps, Keep, MirResult, MissingAnswer, Saves, Slot, Storage, Table,
)
from tpy_thir import (
    Binding, BindingKind, Block, BuiltinDecl, Bytes, Call, ClassDecl, ClassId, Effects, ExprStmt,
    FuncId, FunctionDecl, Global, GlobalDecl, Literal, Local, LocalDecl, Module, NativeFunction,
    ParamDecl, Program, Read, Return, Stmt, Store, Str, Type, Value, check, number, walk,
)

STR, BYTES = Str(), Bytes()
VIEW, OWN = Storage.VIEW, Storage.OWN
HOMES = {"main": Home("app::prog", "prog.hpp")}
G = Global("main", None, "G")
# A constant of a class.
FINAL = Global("main", "K", "name")
LONG = "longer than fifteen bytes"


def _add(t: Type, name: str, cpp: str, adopts: frozenset[int] = frozenset({0})) -> FunctionDecl:
    return FunctionDecl(FuncId("lib", None, name), (ParamDecl("a", t), ParamDecl("b", t)), t,
                        NativeFunction(Effects(), {"cpp": Binding(BindingKind.FUNCTION, cpp)},
                                       adopts=adopts), may_interrupt=False)


ADD = _add(STR, "add", "tpy::str_concat")
BOTH = _add(BYTES, "both", "tpy::bytes_concat")
JOIN = _add(STR, "join", "lib::join", frozenset())
GIVEN = FunctionDecl(FuncId("lib", None, "given"), (ParamDecl("a", BYTES),), BYTES,
                     NativeFunction(Effects(), {"cpp": Binding(BindingKind.FUNCTION, "lib::given")}),
                     may_interrupt=False)
SAY = FunctionDecl(FuncId("lib", None, "say"), (ParamDecl("a", STR),), UNIT, NativeFunction(
    Effects(), {"cpp": Binding(BindingKind.TEMPLATE, "cout << {0}")}), may_interrupt=False)
SIZE = FunctionDecl(FuncId("lib", None, "size"), (ParamDecl("a", STR),), I32, NativeFunction(
    Effects(), {"cpp": Binding(BindingKind.FUNCTION, "tpy::size")}), may_interrupt=False)
SAME = number(FunctionDecl(FuncId("main", None, "same"), (ParamDecl("a", STR),), STR,
                           (Return(read("a")),), may_interrupt=False))


def add(a: Value, b: Value) -> Value:
    return call(ADD.id, a, b, gives=STR)


def both(a: Value, b: Value) -> Value:
    return call(BOTH.id, a, b, gives=BYTES)


def text(s: str) -> Literal:
    return Literal(s, STR)


def data(s: bytes) -> Literal:
    return Literal(s, BYTES)


def _at(n: Stmt | Value) -> int:
    assert n.number is not None
    return n.number


def printed(*body: Stmt, moves: tuple[bool, ...] = (), saved: tuple[int, ...] = (),
            keep: Keep = Keep.OWN, result: Type = UNIT, params: tuple[tuple[str, Type], ...] = (),
            storage: Mapping[str, Storage] | None = None, whole: bool = False,
            builtins: tuple[BuiltinDecl, ...] = BUILTINS, views: tuple[ClassDecl, ...] = VIEWS,
            gives: tuple[bool, ...] = (), **locals: Type) -> str:
    """The lines of a function. `moves`: the answers for the operands that may be taken over,
    in the order they stand in, `gives` for the variables that stores give, no where it says
    nothing. `saved`: what runs before the first statement, and is kept as `keep`."""
    fn = number(replace(func("f", *params, result=result, body=body),
                        locals=tuple(LocalDecl(n, t) for n, t in locals.items())))
    answers = MirResult(storage=Table("storage", dict(storage or {})))
    for n in walk(fn.statements):
        if isinstance(n, Stmt):
            answers.saves.put(_at(n), Saves(tuple(
                (s, keep) for s in saved if n is fn.statements[0])))
        if isinstance(n, Block):
            answers.saves.put(_at(n.value), Saves())
        if isinstance(n, Store) and isinstance(n.place, Local) and n.place.name in locals:
            if n.place.name not in answers.slots:
                at = fn.statements.index(n) if n in fn.statements else 0
                answers.slots.put(n.place.name, Slot(BodyId(), at, _at(n), starts=True))
    taken = [_at(n.args[0]) for n in walk(fn.statements)
             if isinstance(n, Call) and n.target.func in (ADD.id, BOTH.id)]
    for number_, yes in zip(taken, moves):
        answers.moves.put(number_, yes)
    for (_, number_), yes in zip_longest(reads_given(fn), gives, fillvalue=False):
        answers.moves.put(number_, yes)
    start = number(func("__init__"))
    natives = (ADD, BOTH, GIVEN, JOIN, SAY, SIZE)
    program = Program((*map(Module, ("lib", "builtins", "tpy")), Module("main", start.id)),
                      (*natives, SAME, start, fn),
                      (*views, ClassDecl(ClassId("main", "K"), ())), (),
                      (GlobalDecl(G, STR), GlobalDecl(replace(G, name="H"), BYTES),
                       GlobalDecl(FINAL, STR, True, value=text("n"))), "main",
                      builtins)
    assert check(program) == ()
    same = MirResult(storage=Table("storage", {"a": VIEW}))
    same.saves.put(_at(SAME.statements[0]), Saves())
    [(_, given)] = reads_given(SAME)
    same.moves.put(given, False)
    code = print_program(program, {start.id: MirResult(), SAME.id: same, fn.id: answers},
                         HOMES, lambda name: name, is_kept)["main"].code
    if whole:
        return code
    lines = code[code.index(" f("):]
    return "\n".join(line.removeprefix("    ") for line in
                     lines[lines.index("\n") + 1:lines.index("\n}\n")].split("\n"))


@pytest.mark.parametrize("v, cpp", [
    (text("ab"), '"ab"sv'),
    (text(""), '""sv'),
    (text('q"\\n\n\t\r'), r'''"q\"\\n\n\t\r"sv'''),
    # What follows an octal number of three digits is never read as a part of it.
    (text("a\x001\x7f9"), r'''"a\0001\1779"sv'''),
    (text("\u00e9?"), r'''"\303\251?"sv'''),
    # Two question marks in a row may start a trigraph.
    (text("??/ ?? ? ????"), r'''"?\?/ ?\? ? ?\?\?\?"sv'''),
])
def test_a_constant_text_for_a_native_function(v: Value, cpp: str) -> None:
    assert printed(ExprStmt(call(SAY.id, v, gives=UNIT))) == f"cout << {cpp};"


def test_a_constant_elsewhere() -> None:
    s, t, b = (Local(n) for n in "stb")
    assert printed(
        Store(s, text("a")), Store(t, text("a\0b")), Store(b, data(b"\xff\0")),
        ExprStmt(call(SAME.id, text("a"), gives=STR)), Store(G, text("a\0b")),
        storage={"s": OWN, "t": OWN, "b": OWN}, s=STR, t=STR, b=BYTES) == r"""
std::string s = "a";
std::string t = std::string("a\000b"sv);
::tpy::Bytes b = ::tpy::Bytes(::tpy::bytes_literal("\377\000", 2));
::app::prog::same("a");
G = "a\000b"sv;""".lstrip()
    assert "(\"?\\?'\", 3)" in printed(Return(data(b"??'")), result=BYTES)
    # A view of a constant needs nothing of its own.
    assert printed(Store(s, text("a")), Store(b, data(b"x")), storage={"s": VIEW, "b": VIEW},
                   s=STR, b=BYTES) == ('std::string_view s = "a";\n'
                                       '::tpy::BytesView b = ::tpy::bytes_literal("x", 1);')


def test_a_text_that_cpp_cannot_have_is_an_error() -> None:
    with pytest.raises(Gaps, match="a text with half a character in it is not"):
        printed(ExprStmt(call(SAY.id, text("\ud800"), gives=UNIT)))


def test_what_the_suffix_means_is_said_only_where_it_is_used() -> None:
    said = "using namespace std::string_view_literals;"
    assert said in printed(ExprStmt(call(SAY.id, text("a"), gives=UNIT)), whole=True)
    assert said not in printed(ExprStmt(call(SAME.id, text("a"), gives=STR)), whole=True)


def test_variables_and_parameters() -> None:
    params = (("p", STR), ("q", STR), ("r", BYTES))
    v, w, o, c = (Local(n) for n in ("v", "w", "o", "c"))
    whole = printed(
        Store(v, read("p")), Store(o, read("p")), Store(w, read("o")), Store(Local("q"), read("v")),
        Store(Local("p"), read("w")), Store(Local("r"), Read(replace(G, name="H"))),
        Store(c, read("r")), Store(replace(G, name="H"), read("r")),
        Store(Local("r"), data(b"x")), Return(read("v")),
        params=params, result=STR, whole=True, v=STR, w=STR, o=STR, c=BYTES,
        storage={"p": VIEW, "q": OWN, "r": VIEW, "v": VIEW, "o": OWN, "w": VIEW, "c": OWN})
    assert """
std::string f(std::string_view p, std::string_view __param_q, ::tpy::BytesView r) {
    std::string q{__param_q};
    std::string_view v = p;
    std::string o = std::string(p);
    std::string_view w = o;
    q = v;
    p = w;
    r = H;
    ::tpy::Bytes c = ::tpy::Bytes(r);
    H = r;
    r = ::tpy::bytes_literal("x", 1);
    return std::string(v);
}
""" in whole
    with pytest.raises(MissingAnswer):
        printed(Return(read("p")), params=params[:1], result=STR)


def test_every_type_in_a_function_has_the_declared_name() -> None:
    v, o, w, c, d = (Local(n) for n in "vowcd")
    whole = printed(
        Store(v, read("p")), Store(o, read("p")), Store(w, read("o")), Store(Local("q"), read("v")),
        Store(c, read("r")), Store(d, read("r")),
        Store(o, add(call(SAME.id, text("b"), gives=STR), text("c"))), Return(read("v")),
        params=(("p", STR), ("q", STR), ("r", BYTES)), result=STR, whole=True, moves=(False,),
        v=STR, w=STR, o=STR, c=BYTES, d=BYTES, saved=(0,),
        storage={"p": VIEW, "q": OWN, "r": VIEW, "v": VIEW, "o": OWN, "w": VIEW, "c": OWN,
                 "d": VIEW},
        builtins=named(str="::my::Text", bytes="::my::Bytes"),
        views=named_views(StrView="::my::TextView", BytesView="::my::BytesView"))
    assert """
::my::Text f(::my::TextView p, ::my::TextView __param_q, ::my::BytesView r) {
    ::my::Text q{__param_q};
""" in whole
    assert "::my::Text __s0 = ::my::Text(p);" in whole
    assert """
    ::my::Text o = ::my::Text(p);
    ::my::TextView w = o;
    q = v;
    ::my::Bytes c = ::my::Bytes(r);
    ::my::BytesView d = r;
    o = ::tpy::str_concat(::my::TextView{::app::prog::same("b")}, "c"sv);
    return ::my::Text(v);
}
""" in whole
    names = whole[whole.index("::my::Text f("):]
    assert "std::string" not in names and "::tpy::Bytes" not in names


def test_what_the_result_may_take_over_is_said_by_the_analysis() -> None:
    o, v = Local("o"), Local("v")
    held = {"o": OWN, "v": VIEW}
    b = text("b")

    def last(value: Value, *moves: bool) -> str:
        return printed(Store(o, text("a")), Store(v, text("c")), Store(o, value), moves=moves,
                       storage=held, o=STR, v=STR).splitlines()[-1]

    assert last(add(read("o"), b), True) == "o = ::tpy::str_concat(std::move(o), \"b\"sv);"
    assert last(add(read("o"), b), False) == "o = ::tpy::str_concat(o, \"b\"sv);"
    assert last(add(read("v"), b), False) == "o = ::tpy::str_concat(v, \"b\"sv);"
    assert last(add(add(text("x"), b), read("o")), False, True) == (
        'o = ::tpy::str_concat(::tpy::str_concat("x"sv, "b"sv), o);')
    same = call(SAME.id, b, gives=STR)
    assert last(add(same, b), True) == 'o = ::tpy::str_concat(::app::prog::same("b"), "b"sv);'
    # Nobody else may take over what has no name, whoever still needs it.
    assert last(add(same, b), False) == (
        'o = ::tpy::str_concat(std::string_view{::app::prog::same("b")}, "b"sv);')
    joined = call(JOIN.id, b, b, gives=STR)
    assert last(add(joined, b), False) == (
        'o = ::tpy::str_concat(std::string_view{::lib::join("b"sv, "b"sv)}, "b"sv);')
    # One that has nothing to take over is given as to any other function.
    assert last(add(same, b)) == 'o = ::tpy::str_concat(::app::prog::same("b"), "b"sv);'


def test_what_a_store_may_take_over_is_said_by_the_analysis() -> None:
    a, b = Local("a"), Local("b")
    held, params = {"a": OWN, "b": OWN, "p": VIEW}, (("p", STR),)

    def lines(*body: Stmt, gives: tuple[bool, ...], **locals: Type) -> list[str]:
        return printed(Store(a, add(read("p"), text("x"))), *body, moves=(False,), params=params,
                       gives=gives, storage=held, a=STR, **locals).splitlines()[1:]

    for yes, given in ((True, "std::move(a)"), (False, "a")):
        assert lines(Store(G, read("a")), gives=(yes,)) == [f"G = {given};"]
        assert lines(Store(b, read("a")), gives=(yes,), b=STR) == [f"std::string b = {given};"]
        assert lines(Store(b, text("y")), Store(b, read("a")), gives=(yes,), b=STR) == [
            'std::string b = "y";', f"b = {given};"]
        # After steps of a macro, and in one of them.
        say = ExprStmt(call(SAY.id, text("s"), gives=UNIT))
        assert lines(Store(G, Block((say,), read("a"))), gives=(yes,)) == [
            f'G = ({{ cout << "s"sv; {given}; }});']
        assert lines(ExprStmt(call(SAY.id, Block((Store(G, read("a")),), text("s")), gives=UNIT)),
                     gives=(yes,)) == [f'cout << ({{ G = {given}; "s"; }});']
    # A view is not asked about, and C++ moves by itself what is returned by its name.
    held["b"] = VIEW
    assert lines(Store(b, read("a")), gives=(True,), b=STR) == ["std::string_view b = a;"]
    for yes in (True, False):
        assert printed(Store(a, text("x")), Return(read("a")), storage=held, result=STR,
                       gives=(yes,), a=STR).splitlines()[1:] == ["return a;"]


@pytest.mark.parametrize("last", [Store(G, read("p")), Return(read("p"))])
def test_a_store_or_return_without_an_answer_is_an_error(last: Stmt) -> None:
    fn = number(func("f", ("p", STR), result=STR if isinstance(last, Return) else UNIT,
                     body=(last,)))
    answers = MirResult(storage=Table("storage", {"p": VIEW}))
    answers.saves.put(_at(fn.statements[0]), Saves())
    start = number(func("__init__"))
    program = Program((Module("builtins"), Module("tpy"), Module("main", start.id)), (start, fn),
                      VIEWS, (), (GlobalDecl(G, STR),), "main", BUILTINS)
    with pytest.raises(MissingAnswer, match="no answer in moves"):
        print_program(program, {start.id: MirResult(), fn.id: answers}, HOMES, lambda n: n, is_kept)


def test_a_new_object_of_what_a_native_function_gives() -> None:
    """It may be a view, or a text of another class."""
    b = data(b"b")
    assert printed(
        Store(Local("s"), call(JOIN.id, text("a"), text("b"), gives=STR)),
        Store(Local("s"), call(JOIN.id, text("a"), text("b"), gives=STR)),
        Store(Local("b"), both(b, b)), Store(Local("b"), both(read("b"), b)),
        Return(call(JOIN.id, text("a"), text("b"), gives=STR)), moves=(False, True), result=STR,
        storage={"s": OWN, "b": OWN}, s=STR, b=BYTES) == """\
std::string s = std::string(::lib::join("a"sv, "b"sv));
s = ::lib::join("a"sv, "b"sv);
::tpy::Bytes b = ::tpy::bytes_concat(::tpy::bytes_literal("b", 1), ::tpy::bytes_literal("b", 1));
b = ::tpy::bytes_concat(std::move(b), ::tpy::bytes_literal("b", 1));
return std::string(::lib::join("a"sv, "b"sv));"""


def test_bytes_go_into_the_memory_that_is_there() -> None:
    b, x = Local("b"), data(b"x")
    given = call(GIVEN.id, read("b"), gives=BYTES)
    assert printed(
        Store(b, x), Store(b, x), Store(b, given), Store(b, both(read("b"), x)),
        Store(b, read("p")), Store(replace(G, name="H"), given), moves=(True,),
        params=(("p", BYTES),), storage={"b": OWN, "p": VIEW}, b=BYTES).splitlines()[1:] == [
            'b = ::tpy::bytes_literal("x", 1);',
            'b = ::lib::given(b);',
            'b = ::tpy::bytes_concat(std::move(b), ::tpy::bytes_literal("x", 1));',
            'b = p;',
            'H = ::lib::given(b);']
    # A view is pointed elsewhere, and what was saved is a value of its own.
    assert printed(Store(b, x), Store(b, x), storage={"b": VIEW}, b=BYTES).splitlines()[1] == (
        'b = ::tpy::bytes_literal("x", 1);')
    assert "    H = std::move(__s0);" in printed(Store(replace(G, name="H"), read("p")), saved=(0,),
                                      params=(("p", BYTES),), storage={"p": VIEW})


def test_what_runs_before_the_rest_keeps_a_text_of_its_own() -> None:
    p = (("p", STR),)
    assert printed(Return(add(read("p"), text("b"))), moves=(False,), saved=(0,), params=p,
                   result=STR, storage={"p": VIEW}) == """\
{
    std::string __s0 = std::string(p);
    return ::tpy::str_concat(std::move(__s0), "b"sv);
}"""
    # A view of what the steps of a block hold may not leave them.
    block = Block((Store(Local("x"), read("p")),), read("x"))
    assert printed(ExprStmt(call(SAY.id, block, gives=UNIT)), params=p,
                   storage={"p": VIEW, "x": VIEW}, x=STR) == (
        "cout << ({ std::string_view x = p; (std::string(x)); });")


def test_a_constant_of_a_class_is_looked_at_where_it_stands() -> None:
    """Also where steps give it: nothing of it ends with them."""
    says = ExprStmt(call(SAY.id, text("a"), gives=UNIT))

    def through() -> Block:
        return Block((says,), Read(FINAL))

    say = 'cout << "a"sv;'
    assert printed(ExprStmt(call(SAY.id, through(), gives=UNIT))) == (
        f"cout << ({{ {say} K::name; }});")
    # A block around it is no other case, and what keeps the text has a copy.
    around = Block((says,), through())
    assert printed(Store(G, around), Store(Local("s"), through()), Store(Local("t"), around),
                   storage={"s": OWN, "t": VIEW}, s=STR, t=STR) == f"""\
G = ({{ {say} ({{ {say} K::name; }}); }});
std::string s = std::string(({{ {say} K::name; }}));
std::string_view t = ({{ {say} ({{ {say} K::name; }}); }});"""
    assert printed(ExprStmt(add(through(), through())), moves=(False,), saved=(4,),
                   keep=Keep.VIEW) == f"""\
{{
    std::string_view __s0 = ({{ {say} K::name; }});
    (void)(::tpy::str_concat(__s0, ({{ {say} K::name; }})));
}}"""


def test_a_native_function_by_its_name() -> None:
    assert printed(Return(call(SIZE.id, read("p"), gives=I32)), params=(("p", STR),),
                   storage={"p": VIEW}, result=I32) == "return ::tpy::size(p);"
