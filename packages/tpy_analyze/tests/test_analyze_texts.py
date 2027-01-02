"""What the analysis answers about texts: which variable looks at a text that another one has,
where the result of `+` may take over the text on its left, and where a store may take over what a
variable has."""

from __future__ import annotations

from dataclasses import replace

import pytest

from analyze_samples import effects
from thir_samples import BOOL, I32, UNIT, call, func, num, op, read, reads_given
from tpy_analyze import analyze
from tpy_analyze.does import Doing
from tpy_analyze.moves import moves
from tpy_analyze.saves import Operands
from tpy_analyze.slots import Variables, slots
from tpy_mir import Counter, Keep, MirBody, MirResult, Storage
from tpy_thir import (
    BigInt, Binding, BindingKind, Block, Break, Bytes, Call, ClassDecl, ClassId, Convert, Count, ExprStmt,
    ForEach, FuncId, FunctionDecl, Global, GlobalDecl, If, Literal, Local, LocalDecl, Logic, LogicOp, Module,
    NativeFunction, ParamDecl, Program, Read, Return, Stmt, Store, Str, Type, Value, While,
    check, index_of, number, walk,
)

STR = Str()
G, H = Global("main", None, "G"), Global("main", None, "H")
# A constant of a class, and a variable of one.
FINAL, CHANGED = Global("main", "K", "name"), Global("main", "K", "changed")
VIEW, OWN = Storage.VIEW, Storage.OWN
P, Q, A, B, C, K = (Local(n) for n in "pqabck")


def text(s: str = "longer than fifteen bytes", t: Type = STR) -> Literal:
    return Literal(s if t == STR else s.encode(), t)


def _native(name: str, *params: Type, result: Type = STR,
            adopts: frozenset[int] = frozenset()) -> FunctionDecl:
    return FunctionDecl(
        FuncId("lib", None, name), tuple(ParamDecl(f"p{k}", t) for k, t in enumerate(params)),
        result, NativeFunction(effects(), {"cpp": Binding(BindingKind.TEMPLATE, name)},
                               adopts=adopts), may_interrupt=False)


FIRST = frozenset({0})
ADD = _native("add", STR, STR, adopts=FIRST)
ASKED = _native("asked", STR, STR, adopts=FIRST)
SAME_TEXT = _native("same_text", STR, STR, result=BOOL)
SAYS = _native("says", STR, result=UNIT)
SIZE = _native("size", STR, result=I32)
# A function of the library may give the text of a variable without a word.
SOME_TEXT = _native("some_text", STR)
CUT = _native("cut", STR, I32, adopts=FIRST)
PAIR = _native("pair", STR, STR, adopts=frozenset({1}))
BYTES_ADD = _native("bytes_add", Bytes(), Bytes(), result=Bytes(), adopts=FIRST)
INT_ADD = _native("int_add", BigInt(), BigInt(), result=BigInt(), adopts=FIRST)
CUT3 = _native("cut3", I32, STR, I32, adopts=frozenset({1}))
PLUS = _native("plus", I32, I32, result=I32)
NOTED = func("noted", ("n", STR), result=I32, body=(Store(G, text()), Return(num(1))))
SETS = func("sets", ("n", STR), result=STR, body=(Store(G, text()), Return(read("n"))))
NEW = func("new", ("n", STR), result=STR, body=(Return(read("n")),))
BOTH = _native("both", STR, STR, adopts=frozenset({0, 1}))
# What another operand may be a view of, and a call that also has one that says nothing of texts.
PART = _native("part", STR, I32)
ASKED3 = _native("asked3", STR, STR, I32, adopts=FIRST)
LOOK = func("look", result=STR, body=(Return(Read(G)),))
FUNCTIONS = (ADD, ASKED, ASKED3, BOTH, LOOK, PART, CUT3, PLUS, NOTED, CUT, SAME_TEXT, SAYS, SIZE, SOME_TEXT, PAIR,
             BYTES_ADD, INT_ADD, SETS, NEW)


def of(f: FunctionDecl, *args: Value) -> Call:
    return call(f.id, *args, gives=f.result)


def add(a: Value, b: Value) -> Call:
    return of(ADD, a, b)


def f(*body: Stmt, t: Type = STR) -> FunctionDecl:
    """`p`, `q`: parameters. `a`, `b`, `c`: locals, as far as the body names them."""
    names = sorted({n.place.name for n in walk(body) if isinstance(n, (Read, Store))
                    and isinstance(n.place, Local)} - {"p", "q", "k"})
    fn = func("f", ("p", t), ("q", t), ("k", I32), result=t,
              body=body if body and isinstance(body[-1], Return) else (*body, Return(text(t=t))))
    return number(replace(fn, locals=tuple(LocalDecl(n, t) for n in names)))


def analyzed(fn: FunctionDecl, t: Type = STR) -> MirResult:
    functions = tuple(g if g.native is not None else number(g) for g in FUNCTIONS)
    own = (GlobalDecl(FINAL, STR, True, value=text()), GlobalDecl(CHANGED, STR, value=text()))
    program = Program((Module("lib"), Module("main")), (*functions, fn),
                      (ClassDecl(ClassId("main", "K"), ()),), (),
                      (GlobalDecl(G, STR), GlobalDecl(H, t), *own), "main")
    assert check(program) == ()
    return analyze(program).results[fn.id]


SOME = Logic(LogicOp.AND, of(SAME_TEXT, text(), text()), Literal(True, BOOL))
A_NEW, A_CONST = Store(A, add(read("p"), text())), Store(A, text())
B_A = Store(B, read("a"))


def after_call(g: Global) -> Block:
    """`mk().g`, where the call may change every variable."""
    return Block((ExprStmt(of(SETS, text())),), Read(g))


def loop(*body: Stmt) -> ForEach:
    return ForEach(K, Count(num(0), num(9), num(1)), body)


# ------------------------------------------------------------- which variable has its own

@pytest.mark.parametrize("name, how, body", [
    # A constant, in several places too.
    ("b", VIEW, (Store(B, text()),)),
    ("b", VIEW, (Store(B, text()), Store(B, text("b")))),
    ("b", VIEW, (Store(B, text()), While(SOME, (Store(B, text("b")),)))),
    ("b", VIEW, (Store(B, text()), If(SOME, (Store(B, read("p")),), (Store(B, read("q")),)))),
    # Another variable that stays, from the declaration of the local on.
    ("b", VIEW, (A_NEW, B_A, Store(B, text()))),
    ("b", VIEW, (A_NEW, A_NEW, B_A, Store(B, text()))),
    ("b", OWN, (A_NEW, B_A, Store(B, text()), A_NEW)),
    # Also where the store itself stands further on.
    ("b", OWN, (A_NEW, Store(B, text()), A_NEW, B_A)),
    ("b", OWN, (A_NEW, Store(B, text()), While(SOME, (B_A, A_NEW)))),
    # To point a view elsewhere is a store.
    ("b", OWN, (A_CONST, B_A, Store(B, text()), Store(A, read("p")))),
    ("a", VIEW, (A_CONST, B_A, Store(B, text()), Store(A, read("p")))),
    # The other one lives in the same list, or around it.
    ("b", VIEW, (A_NEW, If(SOME, (B_A, Store(B, text()))))),
    ("b", OWN, (Store(B, text()), If(SOME, (A_NEW, B_A)), ExprStmt(of(SAYS, read("b"))))),
    ("b", OWN, (Store(B, text()), While(SOME, (A_NEW, B_A)), ExprStmt(of(SAYS, read("b"))))),
    # A variable of the module, and a call that may change it.
    ("b", VIEW, (Store(B, text()), Store(B, Read(G)))),
    ("b", OWN, (Store(B, text()), Store(B, Read(G)), Store(G, text()))),
    ("b", OWN, (Store(B, text()), Store(B, Read(G)), ExprStmt(of(SETS, text())))),
    ("b", VIEW, (Store(B, text()), Store(B, Read(G)), ExprStmt(of(NEW, text())))),
    ("b", VIEW, (Store(B, text()), Store(B, Read(G)), Store(H, text()))),
    # Anything else is new.
    ("b", OWN, (Store(B, text()), Store(B, add(text(), text())))),
    ("b", OWN, (Store(B, text()), Store(B, of(NEW, text())))),
    ("b", OWN, (Store(B, text()), Store(B, Block((), read("p"))))),
    # A constant of a class is there as long as the program, whatever runs before it.
    ("b", VIEW, (Store(B, Read(FINAL)), ExprStmt(of(SETS, text())))),
    ("b", VIEW, (Store(B, after_call(FINAL)), Store(B, text()), Store(B, Read(FINAL)))),
    ("b", OWN, (Store(B, after_call(CHANGED)),)),
    # A parameter, of which the list is the whole body.
    ("p", VIEW, ()),
    ("p", VIEW, (Store(P, text()),)),
    ("p", VIEW, (Store(P, read("q")),)),
    ("p", OWN, (Store(Q, text()), Store(P, read("q")))),
    ("p", VIEW, (Store(P, Read(G)),)),
    ("p", OWN, (Store(G, text()), Store(P, Read(G)))),
    ("p", OWN, (A_CONST, Store(P, read("a")))),
    ("p", OWN, (Store(P, add(read("p"), text())),)),
    # Itself: nothing new, but a store.
    ("p", OWN, (Store(P, read("p")),)),
])
def test_who_has_a_text_of_its_own(name: str, how: Storage, body: tuple[Stmt, ...]) -> None:
    assert analyzed(f(*body)).storage[name] is how


def test_a_constant_that_runs_early_needs_no_copy() -> None:
    for g, how in (FINAL, Keep.VIEW), (CHANGED, Keep.OWN):
        r = analyzed(f(ExprStmt(of(SAME_TEXT, after_call(g), after_call(g)))))
        assert [k for s in r.saves.values() for _, k in s.operands] == [how]


def test_a_reference_to_an_int_cannot_look_elsewhere() -> None:
    def storage(t: Type, value: Value) -> Storage:
        return analyzed(f(Store(P, value), t=t), t).storage["p"]

    assert storage(STR, text()) is VIEW
    assert storage(Bytes(), text(t=Bytes())) is VIEW
    fn = func("f", ("p", BigInt()), ("q", BigInt()), result=UNIT, body=(Store(P, read("q")),))
    assert analyzed(number(fn)).storage["p"] is OWN


# --------------------------------------------------- what the result of `+` may take over

def asked(a: Value, b: Value) -> Call:
    """The one `+` of a body that a test asks about."""
    return of(ASKED, a, b)


APPEND = Store(A, asked(read("a"), text()))
APPENDED = Store(A, add(read("a"), text()))
SAYS_A, SAYS_ASKED = (ExprStmt(of(SAYS, v)) for v in (read("a"), asked(read("a"), text())))
LAST = Return(read("a"))
NONE = Literal(None, UNIT)
SAYS_B, SAYS_C = (ExprStmt(of(SAYS, read(n))) for n in ("b", "c"))
C_A, C_B, D = Store(C, read("a")), Store(C, read("b")), Local("d")
LOOKS = (B_A, SAYS_B)
ASKS = Return(asked(read("a"), text()))


@pytest.mark.parametrize("yes, body", [
    (True, (A_NEW, APPEND)),
    (True, (A_NEW, While(SOME, (APPEND,)))),
    (True, (A_NEW, Return(asked(read("a"), text())))),
    # Nobody reads it before the next store to it, on any way.
    (False, (A_NEW, Store(B, asked(read("a"), text())), LAST)),
    (True, (A_NEW, Store(B, asked(read("a"), text())), A_NEW, LAST)),
    (False, (A_NEW, If(SOME, (A_NEW,)), Store(B, asked(read("a"), text())),
             If(SOME, (A_NEW,)), LAST)),
    (False, (A_NEW, While(SOME, (Store(B, asked(read("a"), text())),)))),
    (True, (A_NEW, While(SOME, (Store(B, asked(read("a"), text())), Break())))),
    (False, (A_NEW, loop(ExprStmt(of(SAYS, read("a"))), Store(B, asked(read("a"), text()))))),
    # Of the same statement the right side alone reads it, and gives a new text.
    (False, (A_NEW, Store(A, asked(read("a"), read("a"))))),
    (True, (A_NEW, Store(A, asked(read("a"), of(NEW, read("a")))))),
    (False, (A_NEW, Store(A, asked(read("a"), of(SOME_TEXT, read("a")))))),
    (False, (A_NEW, Store(A, asked(read("a"), Block((), read("a")))))),
    (False, (A_NEW, ExprStmt(of(SAME_TEXT, read("a"), asked(read("a"), text()))))),
    # A view of it that is saved for another reason is a text of its own then.
    (False, (A_NEW, Return(of(ASKED3, read("a"), of(PART, read("a"), num(1)), num(2))))),
    (True, (A_NEW, Return(of(ASKED3, read("a"), of(PART, read("a"), of(NOTED, text())),
                             of(NOTED, text()))))),
    # Another one looks at it.
    (False, (A_NEW, B_A, ExprStmt(of(SAYS, asked(read("a"), text()))),
             ExprStmt(of(SAYS, read("b"))))),
    (False, (A_NEW, B_A, Store(C, asked(read("a"), text())), ExprStmt(of(SAYS, read("b"))))),
    # Only until the end of the list that it lives in: here it is gone.
    (True, (A_NEW, If(SOME, LOOKS), ASKS)),
    (True, (A_NEW, ExprStmt(Block(LOOKS, NONE)), ASKS)),
    (True, (A_NEW, loop(*LOOKS), ASKS)),
    (True, (A_NEW, If(SOME, (B_A, Store(C, read("b")), ExprStmt(of(SAYS, read("c"))))), ASKS)),
    (True, (A_NEW, If(SOME, LOOKS, (SAYS_ASKED,)))),
    (True, (A_NEW, ForEach(K, Count(Block(LOOKS, num(0)), of(SIZE, asked(read("a"), text())),
                                    num(1)), ()))),
    # Here it is not there yet.
    (True, (A_NEW, If(SOME, (SAYS_ASKED,), LOOKS))),
    # It is there, but nothing reads it any more.
    (True, (A_NEW, ExprStmt(Block((B_A,), asked(read("a"), text()))))),
    (True, (A_NEW, B_A, SAYS_B, ASKS)),
    (True, (A_NEW, B_A, C_B, SAYS_C, ASKS)),
    (False, (A_NEW, B_A, loop(SAYS_B, SAYS_ASKED))),
    # The one that is read looks at one that looks at it.
    (False, (A_NEW, B_A, C_B, SAYS_ASKED, SAYS_C)),
    # The call is in that list, or in one inside it.
    (False, (A_NEW, If(SOME, (B_A, SAYS_ASKED, SAYS_B)))),
    (False, (A_NEW, ExprStmt(Block((B_A, SAYS_ASKED), read("b"))))),
    (False, (A_NEW, B_A, If(SOME, (SAYS_ASKED,)), SAYS_B)),
    (False, (A_NEW, B_A, loop(SAYS_ASKED, Break()), SAYS_B)),
    (False, (A_NEW, If(SOME, (B_A, If(SOME, (Store(C, read("b")),)), SAYS_ASKED, SAYS_B)))),
    (False, (A_NEW, ForEach(K, Count(Block((B_A,), of(PLUS, of(SIZE, asked(read("a"), text())),
                                                      of(SIZE, read("b")))), num(9), num(1)), ()))),
    # Two that look at it: in two lists apart, and in one inside the other.
    (False, (A_NEW, If(SOME, (B_A, SAYS_B), (C_A, Store(D, asked(read("a"), text())), SAYS_C)))),
    (False, (A_NEW, If(SOME, (B_A, Store(D, asked(read("a"), text())), SAYS_B), (C_A, SAYS_C)))),
    (False, (A_NEW, B_A, If(SOME, (C_A, SAYS_C)), Store(D, asked(read("a"), text())), SAYS_B)),
    (False, (A_NEW, C_A, If(SOME, (B_A, SAYS_B)), Store(D, asked(read("a"), text())), SAYS_C)),
    (True, (A_NEW, If(SOME, (B_A, SAYS_B), (C_A, SAYS_C)), ASKS)),
    # A parameter looks only at what nothing in the function stores to: that is not handed over
    # anyway.
    (False, (Store(P, Read(G)), If(SOME, (Store(P, read("q")),)),
             Store(H, asked(Read(G), text())))),
    # One of the steps before the store, whatever is stored to.
    (False, (A_NEW, Store(A, Block((B_A,), add(asked(read("a"), text()), read("b")))), LAST)),
    (False, (Store(G, Block((Store(B, Read(G)),), asked(Read(G), read("b")))),)),
    (True, (A_NEW, Store(A, Block(LOOKS, text())), Return(asked(read("a"), text())))),
    # But where the result goes back into the variable, no such view is in use.
    (True, (A_NEW, loop(APPEND), B_A, Return(read("b")))),
    (True, (A_NEW, loop(APPEND, B_A, ExprStmt(of(SAYS, read("b")))))),
    (True, (A_NEW, APPEND, B_A, Store(C, read("b")), Return(read("c")))),
    (True, (A_NEW, APPEND, Store(B, text()), If(SOME, (B_A,)), Return(read("b")))),
    (True, (A_NEW, Store(A, add(asked(read("a"), text()), text())), B_A, Return(read("b")))),
    (True, (Store(P, of(NEW, read("q"))), Store(P, asked(read("p"), text())), Store(B, read("p")),
            Return(read("b")))),
    (True, (Store(G, asked(Read(G), text())), Store(B, Read(G)), Return(read("b")))),
    # One that looks at the old text has its own, so nobody looks at the variable.
    (True, (A_NEW, B_A, APPEND, Return(add(read("a"), read("b"))))),
    # One that only looks at a text has none to hand over.
    (False, (Store(A, read("p")), Return(asked(read("a"), text())))),
    (False, (Return(asked(read("p"), text())),)),
    (True, (Store(P, of(NEW, read("q"))), Return(asked(read("p"), text())))),
    # One of the module, at once.
    (True, (Store(G, asked(Read(G), text())),)),
    (False, (Store(H, asked(Read(G), text())),)),
    (False, (Store(A, asked(Read(G), text())),)),
    (False, (Store(G, asked(Read(G), of(SETS, text()))),)),
    (False, (Store(G, asked(Read(G), Read(G))),)),
    (False, (Store(G, Block((), asked(Read(G), text()))),)),
    (False, (Store(G, add(asked(Read(G), text()), text())),)),
    # Conditions, bounds, and what no way leads to.
    (False, (A_NEW, While(of(SAME_TEXT, asked(read("a"), text()), text()), (APPENDED,)))),
    (True, (A_NEW, If(of(SAME_TEXT, asked(read("a"), text()), text()), (A_NEW,)))),
    (False, (A_NEW, If(of(SAME_TEXT, asked(read("a"), text()), text()), ()), LAST)),
    (True, (A_NEW, If(Logic(LogicOp.AND, SOME, of(SAME_TEXT, asked(read("a"), text()), text())),
                      ()))),
    (False, (A_NEW, If(Logic(LogicOp.AND, of(SAME_TEXT, asked(read("a"), text()), text()),
                             of(SAME_TEXT, read("a"), text())), ()))),
    (True, (A_NEW, ForEach(K, Count(num(0), of(SIZE, asked(read("a"), text())), num(1)), ()))),
    (False, (A_NEW, ForEach(K, Count(num(0), of(SIZE, asked(read("a"), text())), num(1)),
                            (ExprStmt(of(SAYS, read("a"))),)))),
    (False, (A_NEW, LAST, APPEND)),
    # The inner `+` of `a + (a + "!")` is done before the outer one runs.
    (True, (A_NEW, Store(A, asked(read("a"), add(read("a"), text()))))),
    # What a call has made, unless it may be the text of a variable.
    (True, (Return(asked(of(NEW, text()), text())),)),
    (False, (Return(asked(of(SOME_TEXT, read("p")), text())),)),
    # What is saved first is a variable of the output.
    (False, (Return(asked(of(SETS, text()), of(SETS, text()))),)),
    (False, (A_NEW, Store(A, asked(read("a"), Block((Store(A, text()),), text()))))),
    # Lists of statements inside a value: what they read counts, and what they hand over.
    (False, (A_NEW, Store(C, asked(read("a"), Block((If(SOME, (SAYS_A,)),), text()))))),
    (False, (A_NEW, Store(C, asked(read("a"), Block((loop(SAYS_A),), text()))))),
    (True, (A_NEW, Store(C, Block((If(SOME, (SAYS_ASKED,)),), text())))),
    (True, (A_NEW, Store(C, Block((If(SOME, (), (SAYS_ASKED,)),), text())))),
    (False, (A_NEW, Store(C, Block((If(SOME, (SAYS_ASKED,)),), read("a"))))),
    (True, (A_NEW, Store(C, Block((Store(G, asked(Read(G), text())),), text())))),
    (True, (Store(C, Block((loop(Store(G, asked(Read(G), text()))),), text())),)),
    (False, (Store(G, Block((Store(H, asked(Read(G), text())),), text())),)),
    # Of a block that is all of a value each step is a statement of its own, and so is what
    # stands after them.
    (True, (A_NEW, ExprStmt(Block((APPEND,), NONE)), LAST)),
    (True, (A_NEW, Return(Block((SAYS_A,), asked(read("a"), text()))))),
    (True, (A_NEW, Return(Block((SAYS_A,), Block((SAYS_A,), asked(read("a"), text())))))),
    (True, (A_NEW, If(Block((SAYS_ASKED,), of(SAME_TEXT, text(), text())), ()))),
    (False, (A_NEW, Return(Block((SAYS_ASKED,), read("a"))))),
    # Further inside, the statement around it still looks at the variable.
    (False, (A_NEW, ExprStmt(of(SAME_TEXT, read("a"), Block((SAYS_ASKED,), text()))))),
    (True, (A_NEW, ExprStmt(of(SAME_TEXT, text(), Block((SAYS_ASKED,), text()))))),
    # One that is all of a step of a block further inside is asked about once.
    (True, (A_NEW, ExprStmt(of(SAME_TEXT, text(), Block(
        (Store(C, Block((SAYS_ASKED,), text())),), read("c")))))),
    # Each round reads it again.
    (False, (A_NEW, Store(C, Block((While(SOME, (SAYS_ASKED,)),), text())))),
    (False, (A_NEW, Store(C, Block((loop(SAYS_ASKED),), text())))),
    (False, (A_NEW, Store(A, Block((loop(SAYS_ASKED),), text())))),
    # Anything else is not on the list.
    (False, (Return(asked(text(), text())),)),
    (False, (Return(asked(Block((), read("p")), text())),)),
])
def test_what_the_result_may_take_over(yes: bool, body: tuple[Stmt, ...]) -> None:
    assert taken(f(*body)) == [yes]


def taken(fn: FunctionDecl, t: Type = STR) -> list[bool]:
    r = analyzed(fn, t)
    calls = [n for n in walk(fn.statements) if isinstance(n, Call)]
    # Each operand that may be, whatever it is, has an answer, each variable that a `return` or a
    # store to a place with a value of its own gives, and no other.
    assert set(r.moves) == {n.args[k].number for n in calls for g in FUNCTIONS
                            if g.id == n.target.func and g.native is not None
                            for k in g.native.adopts} | set(_given(fn, r))
    seen = (ASKED.id, ASKED3.id, CUT.id, BYTES_ADD.id, INT_ADD.id)
    return [r.moves[k] for n in calls if n.target.func in seen
            for k in [n.args[0].number] if k is not None]


# ------------------------------------------- what a store may take over of a variable

def _given(fn: FunctionDecl, r: MirResult) -> list[int]:
    return [n for s, n in reads_given(fn) if not (
        isinstance(s, Store) and isinstance(s.place, Local) and r.storage[s.place.name] is VIEW)]


def given(fn: FunctionDecl, t: Type = STR) -> list[bool]:
    """The answers for the stores that give a variable, in the order they stand in."""
    r = analyzed(fn, t)
    stores = {n for s, n in reads_given(fn) if isinstance(s, Store)}
    return [r.moves[n] for n in sorted(_given(fn, r)) if n in stores]


GIVES = Store(H, read("a"))


@pytest.mark.parametrize("yes, body", [
    (True, (A_NEW, GIVES)),
    # A local with a text of its own, and one that is a parameter.
    (True, (A_NEW, B_A, Store(B, add(read("b"), text())))),
    (True, (A_NEW, Store(P, read("a")), Store(P, add(read("p"), text())))),
    (True, (Store(P, of(NEW, read("q"))), Store(H, read("p")))),
    # The variable itself.
    (False, (A_NEW, Store(A, read("a")))),
    (False, (A_NEW, Store(A, Block((SAYS_A,), read("a"))), LAST)),
    # One that only looks at a text has none to give.
    (False, (Store(H, read("p")),)),
    (False, (Store(A, read("p")), GIVES)),
    # Another one looks at it: there, not yet there, gone.
    (False, (A_NEW, B_A, GIVES, SAYS_B)),
    (False, (A_NEW, B_A, If(SOME, (GIVES,)), SAYS_B)),
    (False, (A_NEW, If(SOME, (B_A, GIVES, SAYS_B)))),
    (False, (A_NEW, B_A, Store(H, Block((SAYS_B,), read("a"))), SAYS_B)),
    (True, (A_NEW, If(SOME, (GIVES,), LOOKS))),
    (True, (A_NEW, If(SOME, LOOKS), GIVES)),
    (True, (A_NEW, loop(*LOOKS), GIVES)),
    (True, (A_NEW, ExprStmt(Block(LOOKS, NONE)), GIVES)),
    (True, (A_NEW, Store(H, Block((ExprStmt(Block(LOOKS, NONE)),), read("a"))))),
    # In the steps of a block, whose result goes back into the variable.
    (False, (A_NEW, Store(A, add(text(), Block((B_A, GIVES, SAYS_B), text()))))),
    # The statement around it still looks at the variable.
    (False, (A_NEW, ExprStmt(of(SAME_TEXT, read("a"), Block((GIVES,), text()))))),
    (True, (A_NEW, ExprStmt(of(SAME_TEXT, text(), Block((GIVES,), text()))))),
    # Read later, on any way.
    (False, (A_NEW, GIVES, LAST)),
    (True, (A_NEW, GIVES, A_NEW, LAST)),
    (True, (A_NEW, GIVES, A_CONST, LAST)),
    (False, (A_NEW, GIVES, If(SOME, (A_NEW,)), LAST)),
    (True, (A_NEW, GIVES, If(SOME, (A_NEW,), (A_CONST,)), LAST)),
    (False, (A_NEW, If(SOME, (GIVES,)), LAST)),
    (False, (A_NEW, If(SOME, (GIVES,), (SAYS_A,)), If(SOME, (SAYS_A,)))),
    (True, (A_NEW, If(SOME, (GIVES,), (SAYS_A,)))),
    (False, (A_NEW, GIVES, APPENDED)),
    (False, (A_NEW, Store(H, Block((SAYS_A,), read("a"))), LAST)),
    (True, (A_NEW, Store(H, Block((SAYS_A,), read("a"))))),
    (True, (A_NEW, Store(H, Block((SAYS_A,), Block((SAYS_A,), read("a")))))),
    # The next rounds of a loop count, unless it is filled again before.
    (False, (A_NEW, While(SOME, (GIVES,)))),
    (False, (A_NEW, loop(GIVES))),
    (False, (A_NEW, loop(SAYS_A, GIVES))),
    (True, (A_NEW, While(SOME, (GIVES, Break())))),
    (True, (A_NEW, While(SOME, (GIVES, A_NEW)))),
    (False, (A_NEW, While(SOME, (GIVES, If(SOME, (A_NEW,)))))),
    (True, (While(SOME, (A_NEW, GIVES)),)),
    # Also in the steps of a block inside a value.
    (True, (A_NEW, Store(C, add(text(), Block((If(SOME, (GIVES,)),), text()))))),
    (False, (A_NEW, Store(C, add(text(), Block((loop(GIVES),), text()))))),
    (False, (A_NEW, Store(C, add(text(), Block((GIVES,), read("a")))))),
    # What no way leads to.
    (False, (A_NEW, LAST, GIVES)),
])
def test_what_a_store_may_take_over(yes: bool, body: tuple[Stmt, ...]) -> None:
    assert given(f(*body)) == [yes]


def test_of_two_stores_only_the_last_one_may() -> None:
    assert given(f(A_NEW, GIVES, Store(G, read("a")))) == [False, True]
    # One value goes round.
    new = Store(B, add(read("q"), text()))
    turn = (C_A, Store(A, read("b")), Store(B, read("c")))
    assert given(f(A_NEW, new, loop(*turn), SAYS_A, SAYS_B)) == [True] * 3


def test_a_store_to_what_only_looks_is_not_asked_about() -> None:
    r = analyzed(f(Store(B, read("p")), SAYS_B))
    assert r.storage["b"] is VIEW and not r.moves


def test_a_variable_of_the_module_is_not_given_away() -> None:
    assert given(f(Store(H, Read(G)))) == [False]
    assert list(analyzed(f(Return(Read(G)))).moves.values()) == [False]


def test_the_type_says_whether_there_is_something_to_take_over(
        monkeypatch: pytest.MonkeyPatch) -> None:
    for t in (STR, Bytes(), BigInt()):
        fn = f(Store(A, read("p")), Store(P, read("q")), GIVES, Return(read("q")), t=t)
        assert given(fn, t)[-1]
        with monkeypatch.context() as m:
            m.setattr(type(t), "expensive_to_copy", False)
            assert not analyzed(fn, t).moves


def test_a_store_does_not_ask_whether_the_value_can_be_modified(
        monkeypatch: pytest.MonkeyPatch) -> None:
    """It lives on in its new place."""
    fn = f(Store(A, of(NEW, text())), GIVES)
    monkeypatch.setattr(Str, "never_modified", False)
    assert given(fn) == [True]


@pytest.mark.parametrize("own, yes, body", [
    # The next round adds to it.
    (True, False, ()),
    (True, False, (If(SOME, (Break(),)),)),
    # Here no next round comes.
    (True, True, (Break(),)),
    # Stored to, so that the loop counts apart.
    (False, True, (Store(A, num(1, BigInt())),)),
])
def test_the_next_round_needs_the_variable_that_a_loop_counts_in(
        own: bool, yes: bool, body: tuple[Stmt, ...]) -> None:
    big = BigInt()
    show = _native("show", big, result=UNIT, adopts=FIRST)
    counted = Count(num(0, big), read("p"), num(1, big))
    for last in (GIVES, ExprStmt(call(show.id, read("a"), gives=UNIT))):
        fn = number(replace(
            func("f", ("p", big), result=UNIT, body=(ForEach(A, counted, (last, *body)),)),
            locals=(LocalDecl("a", big),)))
        program = Program((Module("lib"), Module("main")), (SAME_TEXT, show, fn), (), (),
                          (GlobalDecl(H, big),), "main")
        assert check(program) == ()
        r = analyze(program).results[fn.id]
        assert list(r.counter.values()) == [Counter.SAME if own else Counter.SEPARATE]
        # `p` is only lent to the function, so the loop copies it.
        assert [r.moves[n] for n in sorted(r.moves)] == [False, yes]


@pytest.mark.parametrize("at", range(3))
def test_a_loop_takes_over_what_it_counts_by(at: int) -> None:
    big = BigInt()
    bounds = [num(0, big), num(9, big), num(1, big)]
    bounds[at] = read("a")
    counts = ForEach(C, Count(*bounds), ())

    def told(*body: Stmt) -> bool:
        fn = f(Store(A, of(INT_ADD, read("p"), num(1, big))), Store(C, num(1, big)), *body,
               Return(num(0, big)), t=big)
        [value] = [n for s, n in reads_given(fn) if isinstance(s, ForEach)]
        return analyzed(fn, big).moves[value]

    assert told(counts) and told(replace(counts, body=(Store(H, read("c")),)))
    # Needed after the loop, in it, and by the next round of one around it.
    assert not told(counts, GIVES)
    assert not told(replace(counts, body=(GIVES,)))
    assert not told(loop(counts))


def test_each_bound_of_a_loop_has_its_value_before_the_next_is_read() -> None:
    big = BigInt()
    a, one = read("a"), num(1, big)
    twice, more = of(INT_ADD, a, a), of(INT_ADD, a, one)

    def told(*bounds: Value, local: Local = C) -> list[bool]:
        fn = f(Store(A, of(INT_ADD, read("p"), one)), Store(C, one),
               ForEach(local, Count(*bounds), ()), Return(num(0, big)), t=big)
        moves = analyzed(fn, big).moves
        return [moves[n] for s, n in reads_given(fn) if isinstance(s, ForEach)]

    assert told(more, a, one) == told(num(0, big), more, a) == [True]
    assert told(a, a, one) == told(a, twice, a) == [False, True]
    assert told(num(0, big), a, one, local=A) == [True]
    assert told(a, twice, a, local=A) == [False, True]

    # The loop stands inside a value, whose other operand may not have its own number yet.
    inside = ForEach(C, Count(num(0, big), a, one), ())
    fn = f(Store(A, of(INT_ADD, read("p"), one)), Store(C, one),
           Return(of(INT_ADD, a, Block((inside,), num(0, big)))), t=big)
    [value] = [n for s, n in reads_given(fn) if isinstance(s, ForEach)]
    assert not analyzed(fn, big).moves[value]


def test_each_variable_has_its_own_answer() -> None:
    says_a, says_b = (ExprStmt(of(SAYS, asked(Read(p), text()))) for p in (A, B))
    new = Store(B, add(read("q"), text()))
    assert taken(f(A_NEW, new, says_a, says_b, LAST)) == [False, True]
    assert taken(f(A_NEW, new, says_a, says_b, Return(read("b")))) == [True, False]


def test_only_what_cannot_be_modified_is_taken_over() -> None:
    for t, plus in ((Bytes(), BYTES_ADD), (BigInt(), INT_ADD)):
        x: Value = text(t=t) if t == Bytes() else num(1, t)
        body = (Store(A, of(plus, x, x)), Store(A, of(plus, read("a"), x)), Return(read("a")))
        assert taken(f(*body, t=t), t) == [False, True]


def test_an_int_without_a_name() -> None:
    """New is what is worked out; what a native function gives may be the number of a variable."""
    given = _native("given", BigInt(), result=BigInt())
    show = _native("show", BigInt(), result=UNIT, adopts=FIRST)
    n = read("n")
    values: tuple[tuple[Value, bool], ...] = (
        (op("add", n, num(1, BigInt()), type=BigInt()), True), (Convert(num(1), BigInt()), True),
        (call(given.id, n, gives=BigInt()), False))
    fn = number(func("f", ("n", BigInt()), result=UNIT,
                     body=tuple(ExprStmt(call(show.id, v, gives=UNIT)) for v, _ in values)))
    program = Program((Module("lib"), Module("main")), (given, show, fn), (), (), (), "main")
    assert check(program) == ()
    moves = analyze(program).results[fn.id].moves
    assert [moves[k] for k in sorted(moves)] == [yes for _, yes in values]


def test_what_is_cheap_to_copy_has_nothing_to_take_over() -> None:
    """The library may say it of a parameter that takes any type with a protocol."""
    plus = _native("plus", I32, I32, result=I32, adopts=FIRST)
    fn = number(func("f", ("n", I32), result=I32, body=(
        Return(of(plus, of(plus, read("n"), num(1)), num(1))),)))
    program = Program((Module("lib"), Module("main")), (plus, fn), (), (), (), "main")
    assert not analyze(program).results[fn.id].moves


def test_a_type_that_does_not_say_whether_it_can_be_modified_is_an_error(
        monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delattr(Str, "never_modified")
    for one in (Return(asked(read("p"), text())), Return(asked(of(NEW, text()), text()))):
        with pytest.raises(TypeError, match="nothing says yet whether it can be modified"):
            analyzed(f(one))
    # Of the other operands nobody asks it.
    monkeypatch.undo()
    assert taken(f(A_NEW, Store(A, of(CUT, read("a"), of(SIZE, read("a")))))) == [True]


def variables(fn: FunctionDecl) -> Variables:
    program = Program((Module("main"),), (*FUNCTIONS, fn), (), (), (GlobalDecl(G, STR),), "main")
    doing = Doing(program, index_of(program))
    doing.looks |= dict.fromkeys((g.id for g in FUNCTIONS), 0)
    return slots(doing, fn, MirResult())


def test_a_loop_that_stores_to_a_variable_is_told() -> None:
    """Its value is not among the stores, so nobody may take these for all."""
    fn = f(Store(K, num(1)), Store(P, text()), loop(Store(Q, text())))
    found = variables(fn)
    assert found.stores["k"] == 2 and len(found.given["k"]) == 1
    assert found.all_given("k") is None
    assert found.all_given("p") == [fn.statements[1]] and found.all_given("a") == []


def test_what_is_not_known_is_an_error() -> None:
    fn = f(A_NEW)
    program = Program((Module("main"),), (fn,), (), (), (), "main")
    index = index_of(program)
    for s, what in ((Stmt(), "the values of"), (ExprStmt(Value()), "what this reads")):
        with pytest.raises(TypeError, match=f"no rule for {what}"):
            result = MirResult()
            ran = Operands(Doing(program, index), replace(fn, body=()), result)
            moves(ran.doing, replace(fn, body=(s,)), MirBody(fn.id, (), ()), Variables(), ran,
                  result)


A_SIZE = of(SIZE, read("a"))
READER = of(NEW, read("a"))


@pytest.mark.parametrize("body, first", [
    # What reads the variable that is handed over runs before the call.
    ((A_NEW, Store(A, of(ASKED, read("a"), READER))), ["new"]),
    ((A_NEW, Store(A, of(PAIR, READER, read("a")))), ["new"]),
    ((A_NEW, Store(A, of(CUT, read("a"), A_SIZE))), ["size"]),
    ((A_NEW, Store(A, of(ASKED, read("a"), add(read("p"), READER)))), ["add"]),
    ((A_NEW, If(Logic(LogicOp.AND, SOME, of(SAME_TEXT, of(ASKED, read("a"), READER), text())),
                ())), ["new"]),
    # Only the function that is called says that it reads it.
    ((Store(G, of(ASKED, Read(G), of(LOOK))),), ["look"]),
    ((Store(G, of(PAIR, of(LOOK), Read(G))),), ["look"]),
    # What runs before the reader and may be noticed after it runs before it still.
    ((A_NEW, Store(A, of(CUT, read("a"), of(PLUS, of(NOTED, text()), A_SIZE)))), ["plus"]),
    ((A_NEW, Store(A, of(CUT3, of(NOTED, text()), read("a"), of(NOTED, read("a"))))),
     ["noted", "noted"]),
    # Nobody else reads it, or it is not handed over.
    ((A_NEW, Store(A, of(ASKED, read("a"), add(read("p"), read("q"))))), []),
    ((Store(G, of(ASKED, Read(G), of(NEW, text()))),), []),
    ((A_NEW, Store(B, of(ASKED, read("a"), READER)), LAST), []),
    ((A_NEW, Store(A, of(ASKED, read("a"), read("a")))), []),
    ((A_NEW, Store(A, of(NEW, of(ASKED, READER, text())))), []),
])
def test_what_reads_a_variable_that_is_handed_over_runs_first(body: tuple[Stmt, ...],
                                                              first: list[str]) -> None:
    fn = f(*body)
    calls = {n.number: n.target.func.name for n in walk(fn.statements) if isinstance(n, Call)}
    assert [calls[n] for s in analyzed(fn).saves.values() for n, _ in s.operands] == first


def test_what_is_saved_for_a_hand_over_has_a_name() -> None:
    """The answer is about the value, which goes into that one; what takes the operand takes that
    one over."""
    fn = f(A_NEW, Store(A, of(BOTH, read("a"), READER)), Store(A, of(BOTH, READER, text())))
    r = analyzed(fn)
    both = [n for n in walk(fn.statements) if isinstance(n, Call) and n.target.func == BOTH.id]
    assert [r.moves[a.number] for n in both for a in n.args if a.number is not None] == [
        True, False, True, False]


def test_it_is_said_of_the_parameter_that_the_library_names() -> None:
    fn = f(A_NEW, Return(of(PAIR, text(), read("a"))))
    r = analyzed(fn)
    last = fn.statements[-1]
    assert isinstance(last, Return) and isinstance(last.value, Call)
    left, right = (a.number for a in last.value.args)
    assert left not in r.moves and right is not None and r.moves[right]
