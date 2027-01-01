"""Which fields of its own objects a function hands over, and what it still needs after each step of
its blocks."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

import pytest

from analyze_samples import f, less
from object_samples import (
    C, C_INIT, GC, LOOKS, O, REF, SAME, at, copy, get, lend, make, move, new, new_o, program, put,
    run, to,
)
from test_analyze_objects import KEEP, MORE, SHOW, join
from thir_samples import BOOL, I32, STR, UNIT, borrow, func, num, op, read, text
from tpy_analyze import analyze, needed
from tpy_analyze.does import Doing
from tpy_mir import Drop, Invoke, MirBody, MirResult, Storage, Suspend
from tpy_thir import (
    Break, Call, ExprStmt, Field, FunctionDecl, If, Literal, Local, LocalDecl, Logic,
    LogicOp, Move, Pointee, Read, Ref, Return, Stmt, Store, Type, Value, While, index_of, walk,
)

SOME = less(read("k"), num(3))
SEEN = Ref(C, True)
SEE = func("see", ("p", SEEN), result=SEEN, body=(Return(read("p")),))
NAME_OF = func("name_of", ("p", REF), result=STR, body=(Return(get("*p.name")),))
LOUDER = func("louder", ("s", STR), result=STR, body=(Return(join(read("s"), text("!"))),))
# It says which object, and looks at a text.
CHOOSE = func("chosen", ("p", REF), ("s", STR), result=REF, body=(
    ExprStmt(to(SHOW, read("s"))), Return(read("p"))))
TAKES = func("takes", ("o", O), result=UNIT, body=(ExprStmt(to(SHOW, get("o.i.name"))),))
FUNCTIONS = (*MORE, SEE, NAME_OF, LOUDER, CHOOSE, TAKES)
TYPES: dict[str, Type] = {"o": O, "a": C, "b": C, "h": C, "q": REF, "seen": SEEN,
                          "whole": Ref(O, True), "s": STR, "t": STR}
A, B, W = make("a"), make("b"), make("o", new_o())
Q_A, Q_B = Store(Local("q"), borrow("a")), Store(Local("q"), borrow("b"))
GIVES, RENEWED = Store(at("*p.name"), get("a.name")), Store(at("a.name"), text("new"))
S, T_S = Store(Local("s"), get("a.name")), Store(Local("t"), read("s"))


def is_(k: int) -> Value:
    return op("eq", read("k"), num(k), type=BOOL)


def shows(v: Value | str) -> Stmt:
    return ExprStmt(to(SHOW, get(v) if isinstance(v, str) else v))


def of(v: Value) -> Read:
    """The text in what `v` refers to."""
    return Read(Field(Pointee(v), "name"))


def analyzed(*body: Stmt) -> tuple[FunctionDecl, MirResult]:
    """`p`, `x`: given. `w`, `v`: handed over. `o`, `a`, `b`, `h`: objects. `q`, `seen`: references."""
    names = {n.name for n in walk(body) if isinstance(n, Local)}
    fn = f(*body, *(() if isinstance(body[-1], Return) else (Return(text("end")),)), result=STR,
           params=(("p", REF), ("x", REF), ("w", C), ("v", O), ("k", I32)),
           **{name: t for name, t in TYPES.items() if name in names})
    made = program(*FUNCTIONS, fn)
    return made.functions[-1], analyze(made).results[fn.id]


def handed(*body: Stmt) -> list[bool]:
    """The answers about fields, in the order these stand in."""
    fn, r = analyzed(*body)
    fields = {n.number for n in walk(fn.statements)
              if isinstance(n, Read) and isinstance(n.place, Field)}
    return [yes for n, yes in sorted(r.moves.items()) if n in fields]


@pytest.mark.parametrize("yes, body", [
    # To a store, to `return`, and to a function that adopts it.
    (True, (A, GIVES)),
    (True, (A, Return(get("a.name")))),
    (True, (A, Return(join(get("a.name"), text("!"))))),
    # Read later, by any name.
    (False, (A, GIVES, shows("a.name"))),
    (False, (A, Q_A, GIVES, shows("*q.name"))),
    (False, (A, Q_A, Store(at("*p.name"), get("*q.name")), shows("a.name"))),
    (False, (A, GIVES, shows(to(NAME_OF, borrow("a"))))),
    (False, (A, GIVES, run(KEEP, move("a"), text("t")))),
    (False, (A, GIVES, make("b", copy(borrow("a"))))),
    # Another field, another object, or a function that does not look at it.
    (True, (A, GIVES, put("a.n", 3), Store(Local("k"), get("a.n")))),
    (True, (A, B, GIVES, shows("b.name"))),
    (True, (A, GIVES, ExprStmt(to(LOOKS, borrow("a"))))),
    # It has another text before that, for certain.
    (True, (A, GIVES, RENEWED, shows("a.name"))),
    (True, (A, Q_A, GIVES, Store(at("*q.name"), text("new")), shows("a.name"))),
    (False, (A, GIVES, If(SOME, (RENEWED,)), shows("a.name"))),
    (False, (A, B, Q_A, If(SOME, (Q_B,)), GIVES, Store(at("*q.name"), text("new")),
             shows("a.name"))),
    (False, (A, Q_A, If(SOME, (Store(Local("q"), read("x")),)), GIVES,
             Store(at("*q.name"), text("new")), shows("a.name"))),
    # The next round.
    (False, (A, While(SOME, (GIVES,)))),
    (True, (A, While(SOME, (GIVES, Break())))),
    (True, (A, While(SOME, (GIVES, RENEWED)))),
    (True, (While(SOME, (A, GIVES)),)),
    # The place that gets it may be the same one.
    (False, (A, Store(at("a.name"), get("a.name")))),
    (False, (A, Q_A, Store(at("*q.name"), get("a.name")))),
    (False, (A, B, Q_A, If(SOME, (Q_B,)), Store(at("a.name"), get("*q.name")))),
    # The rest of the statement reads it.
    (False, (A, Store(Field(Pointee(to(CHOOSE, read("p"), of(borrow("a")))), "name"),
                      get("a.name")))),
    # Later in the statement, by a name of its own, by a call, and by a view.
    (False, (A, Return(join(join(get("a.name"), text("!")), get("a.name"))))),
    (False, (A, Q_A, Return(join(join(get("a.name"), text("!")), to(NAME_OF, read("q")))))),
    (False, (A, S, Return(join(join(get("a.name"), text("!")), read("s"))))),
    # What others have as well: what is given, handed over, or of the module.
    (False, (Store(at("*p.name"), get("*x.name")),)),
    (False, (Store(at("*p.name"), get("w.name")),)),
    (False, (Return(join(get("w.name"), text("!"))),)),
    (False, (A, Q_A, If(SOME, (Store(Local("q"), borrow("w")),)), Return(get("*q.name")))),
    (False, (Return(get("@gc.name")),)),
    (False, (Store(Local("q"), Read(GC)), Return(get("*q.name")))),
    # By a call, of an object without a name, and by a reference for reading only.
    (True, (A, Return(of(to(SAME, borrow("a")))))),
    (True, (Return(of(lend("h"))),)),
    (True, (Return(of(to(SAME, lend("h")))),)),
    (False, (A, Return(of(to(SEE, borrow("a")))))),
    (False, (A, Store(Local("seen"), borrow("a")), Return(get("*seen.name")))),
    # In an object that is in another one: that goes with it, and so does a new one in its place.
    (True, (W, Store(at("*p.name"), get("o.i.name")), shows("o.j.name"))),
    (False, (W, Store(at("*p.name"), get("o.i.name")), run(TAKES, move("o")))),
    (True, (W, Store(at("*p.name"), get("o.i.name")), Store(at("o.i"), new()), shows("o.i.name"))),
    (False, (W, Store(at("*p.name"), get("o.i.name")), Store(at("o.j"), new()), shows("o.i.name"))),
    (False, (Store(at("*p.name"), get("v.i.name")),)),
    (False, (W, Store(Local("whole"), borrow("o")), Return(get("*whole.i.name")))),
    # Something still reads a variable that looks at it.
    (False, (A, S, GIVES, shows(read("s")))),
    (True, (A, S, shows(read("s")), GIVES)),
    (False, (A, S, T_S, GIVES, shows(read("t")))),
    (False, (A, S, Return(join(get("a.name"), read("s"))))),
])
def test_which_fields_are_handed_over(yes: bool, body: tuple[Stmt, ...]) -> None:
    assert handed(*body)[-1 if isinstance(body[-1], Return) else 0:][:1] == [yes]


def test_what_a_constructor_leaves_behind_is_needed() -> None:
    local = Store(Local("t"), get("*self.name"))
    named, longer = Store(at("*self.name"), read("name")), Store(
        Local("t"), join(read("t"), text("!")))
    for last, yes in (((), False), ((Store(at("*self.name"), read("t")),), True)):
        init = replace(C_INIT, body=(put("*self.n", read("n")), named, local, longer, *last),
                       locals=(LocalDecl("t", STR),))
        made = program(*FUNCTIONS, init)
        fn = made.functions[-1]
        value = fn.statements[2].value
        assert analyze(made).results[fn.id].moves[value.number] is yes


@pytest.mark.parametrize("other, first", [
    (to(NAME_OF, borrow("a")), ["name_of"]),
    # By one that looks at it, and by one that looks at that one.
    (to(LOUDER, read("s")), ["louder"]),
    (to(LOUDER, read("t")), ["louder"]),
    (to(LOUDER, text("x")), []),
])
def test_what_reads_a_field_that_is_handed_over_runs_first(other: Value, first: list[str]) -> None:
    fn, r = analyzed(A, S, T_S, shows(read("t")), Return(join(get("a.name"), other)))
    names = {n.number: n.target.func.name for n in walk(fn.statements) if isinstance(n, Call)}
    assert r.storage["s"] is r.storage["t"] is Storage.VIEW
    assert [names[n] for s in r.saves.values() for n, _ in s.operands] == first
    assert [yes for n, yes in r.moves.items() if n not in names][-1]


def many_ways_out(texts: list[Local]) -> tuple[Stmt, ...]:
    """Each `return` needs a text of its own, so all before it need one more."""
    return *(If(is_(k), (Return(Read(t)),)) for k, t in enumerate(texts)), Return(text("end"))


def one_long_or(texts: list[Local]) -> tuple[Stmt, ...]:
    either: Value = is_(0)
    for k in range(1, len(texts)):
        either = Logic(LogicOp.OR, either, is_(k))
    return If(either, (Return(Read(texts[0])),)), Return(join(Read(texts[0]), text("!")))


def nested_ifs(texts: list[Local]) -> tuple[Stmt, ...]:
    inside: Stmt = Store(Local("k"), num(0))
    for k in range(len(texts)):
        inside = If(is_(k), (inside,))
    return inside, Return(Read(texts[0]))


@pytest.mark.parametrize("shape, moved", [
    (many_ways_out, lambda many: many), (one_long_or, lambda many: 2), (nested_ifs, lambda many: 1),
])
def test_without_a_loop_each_block_is_done_once(
        shape: Callable[[list[Local]], tuple[Stmt, ...]], moved: Callable[[int], int],
        monkeypatch: pytest.MonkeyPatch) -> None:
    taken: list[int] = []
    pop = needed.heappop

    def counted(todo: list[int]) -> int:
        taken.append(todo[0])
        return pop(todo)

    monkeypatch.setattr(needed, "heappop", counted)
    for many in (8, 64):
        texts = [Local(f"t{k}") for k in range(many)]
        new = [Store(t, join(text("t"), text("u"))) for t in texts]
        fn = replace(func("f", ("k", I32), result=STR, body=(*new, *shape(texts))),
                     locals=tuple(LocalDecl(t.name, STR) for t in texts))
        taken.clear()
        made = analyze(program(*FUNCTIONS, fn))
        assert list(made.results[fn.id].moves.values()).count(True) == moved(many)
        assert 0 < len(taken) <= len(made.bodies[-1].blocks)


def steps_of(fn: FunctionDecl) -> needed._Steps:
    p = program(fn)
    doing = Doing(p, index_of(p))
    return needed._Steps(needed.Needed(doing, p.functions[-1], MirBody(fn.id, (), ()), {},
                                       MirResult()))


def test_a_step_without_a_rule_is_an_error() -> None:
    """Not one that needs nothing, or what it reads would be handed over before it."""
    steps = steps_of(f(Return(num(1))))
    for s in (Drop(Local("n")), Suspend(read("n"), 0, 0)):
        with pytest.raises(TypeError, match="no rule for what this reads"):
            steps.of(s)
    # A step that no node stands for is looked through, a number that nobody knows is an error.
    into = Local("n")
    assert steps.of(Store(into, read("n"))) == (1, 1)
    assert steps.of(Store(into, Literal(1, I32))) == (0, 1)
    with pytest.raises(KeyError):
        steps.of(Store(into, read("n"), number=99))


def test_a_step_of_the_blocks_alone_reads_only_variables_with_a_plain_value() -> None:
    """Such a step is not looked up in `Doing`, so what the variable looks at, refers to or holds
    would be missed."""
    p = program(*FUNCTIONS, f(A, S, Q_A, shows(read("s")), Return(num(1)), a=C, b=C, q=REF, s=STR))
    fn = p.functions[-1]
    r = analyze(p).results[fn.id]
    assert r.storage["s"] is Storage.VIEW
    steps = needed._Steps(needed.Needed(Doing(p, index_of(p)), fn, MirBody(fn.id, (), ()), {}, r))
    for s in (Store(Local("n"), read("s")), Store(Local("b"), Move(Local("a"))),
              Store(Local("b"), copy(read("q"))), Store(Local("b"), copy(borrow("a"))),
              Store(Local("b"), read("a")), Invoke(None, to(NAME_OF, read("q")), 0)):
        with pytest.raises(TypeError, match="no rule for what this reads"):
            steps.of(s)
    # A counter that is the variable of its loop is one of these, too, if that is.
    steps.names["__count"] = steps.names["s"]
    with pytest.raises(TypeError, match="no rule for what this reads"):
        steps.of(Store(Local("n"), read("__count")))
