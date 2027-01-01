"""Where objects live, what is saved before a call that changes one, which texts of theirs are
looked at or handed over, and which stores of a constructor lead."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from random import Random

import pytest

from analyze_samples import ANY, G, SAY, add, both, f, less, of
from object_samples import (
    C, C_INIT, D, GC, LOOKS, MIX, O, O_INIT, OTHER, OUTER, REF, RENAME, RESET, SAME, at, copy, get,
    in_module, lend, make, method, move, new, new_d, new_o, part, program, put, run, to,
)
from thir_samples import (
    BOOL, I32, STR, UNIT, borrow, call, func, library, num, params, read, reads_given, text,
)
from tpy_analyze import analyze, summarize
from tpy_analyze.slots import _Lives, _Slots
from tpy_mir import (
    BodyId, BodyPart, Gaps, Keep, MirResult, Saves, Slot, Storage, to_text,
)
from tpy_thir import (
    AnyPath, Block, Call, Change, Effects, ExprStmt, Field, FieldDecl, FuncId, FunctionDecl,
    FunctionKind, If, Literal, Local, LocalDecl, Path, Pointee, Read, Ref, Return, Stmt, Store,
    Type, Typing, Value, While, index_of, new_object, number, values_in, walk,
)

VIEW, OWN = Storage.VIEW, Storage.OWN
Q = Local("q")
YES = Literal(True, BOOL)
# `self.name + other`, which may use the text on the left for the result.
JOIN = replace(library(FuncId("lib", None, "join"), C_INIT.params[2:] + (
    replace(C_INIT.params[2], name="other"),), STR, "{0} + {1}", Effects(True, fails=frozenset()),
    kind=FunctionKind.FUNCTION, type_params=()))
JOIN = replace(JOIN, body=replace(JOIN.native, adopts=frozenset({0})))
# `print(s)`, `both(a, b)` of two objects, and one that takes an object over beside a text.
SHOW = func("shows", ("s", STR), result=I32, body=(Return(of(SAY)),))
PAIR = func("pair", ("a", REF), ("b", REF), result=I32, body=(Return(of(SAY)),))
KEEP = func("keep", ("p", C), ("s", STR), body=(ExprStmt(to(SHOW, read("s"))),))
NOISY = func("noisy", ("p", REF), result=REF, body=(ExprStmt(of(SAY)), Return(read("p"))))
PEEK = func("peek", ("o", OUTER), result=I32, body=(Return(get("*o.j.n")),))
MORE = (JOIN, SHOW, PAIR, KEEP, NOISY)


def join(a: Value, b: Value) -> Call:
    return call(JOIN.id, a, b, gives=STR)


def answers(fn: FunctionDecl, *more: FunctionDecl) -> tuple[FunctionDecl, MirResult]:
    p = program(*MORE, *more, fn)
    return p.functions[-1], analyze(p).results[p.functions[-1].id]


def code(*body: Stmt, params: tuple[tuple[str, Type], ...] = (), **locals: Type) -> FunctionDecl:
    return f(*body, result=UNIT, params=params, **locals)


def gaps(fn: FunctionDecl, *more: FunctionDecl) -> list[str]:
    with pytest.raises(Gaps) as e:
        answers(fn, *more)
    return [g.what for g in e.value.found]


def number_of(fn: FunctionDecl, found: Callable[[object], bool]) -> int:
    n, = (n.number for n in walk(fn.statements) if found(n))
    return n


def lent(fn: FunctionDecl, name: str) -> int:
    """The number of the block that lends the new object `name`."""
    return number_of(fn, lambda n: isinstance(n, Block) and new_object(n) is not None
                     and n.value.place == Local(name))


# --------------------------------------------------------- where an object lives

def test_an_object_that_only_its_statement_uses_is_made_in_place() -> None:
    for body in (run(RESET, lend("h")), Store(Local("n"), to(LOOKS, lend("h"))),
                 Store(Field(Pointee(lend("h")), "n"), num(2)),
                 Store(Local("n"), Read(Field(Pointee(to(SAME, lend("h"))), "n")))):
        fn, r = answers(code(body, n=I32, h=C))
        store = number_of(fn, lambda n: isinstance(n, Store) and n.place == Local("h"))
        assert r.slots["h"] == Slot(BodyId(lent(fn, "h")), 0, store, starts=True)
        assert not any(s.operands for s in r.saves.values())


def test_a_named_object_is_declared_where_it_is_made() -> None:
    fn, r = answers(code(make("a"), While(YES, (make("b"), put("b.n", get("a.n")))), a=C, b=C))
    first, loop = fn.statements
    assert dict(r.slots) == {
        "a": Slot(BodyId(), 0, first.number, starts=True),
        "b": Slot(BodyId(loop.number), 0, loop.body[0].number, starts=True)}


def test_a_new_object_for_a_name_of_the_same_list_is_declared_before_the_statement() -> None:
    fn, r = answers(code(Store(Q, lend("h")), put("*q.n"), Store(Q, lend("k")), h=C, k=C, q=REF))
    first, _, second = fn.statements
    assert dict(r.slots) == {
        "h": Slot(BodyId(), 0, first.number, starts=True),
        "q": Slot(BodyId(), 1, first.number, starts=True),
        "k": Slot(BodyId(), 2, second.number, starts=True)}
    # Also where the object is all that the statement gives.
    assert [r.saves[s.number] for s in fn.statements] == [
        Saves(((lent(fn, "h"), Keep.OBJECT),), True), Saves(),
        Saves(((lent(fn, "k"), Keep.OBJECT),), True)]
    # One that is gone with the statement is made where it stands.
    fn, r = answers(code(ExprStmt(to(SAME, lend("h"))), h=C))
    assert r.saves[fn.statements[0].number] == Saves()


def test_an_object_that_a_call_gives_back_lives_as_long_as_the_name() -> None:
    fn, r = answers(code(Store(Q, to(SAME, lend("h"))), put("*q.n"), h=C, q=REF))
    first = fn.statements[0]
    assert r.slots["h"] == Slot(BodyId(), 0, first.number, starts=True)
    s = r.saves[first.number]
    assert s.operands == ((lent(fn, "h"), Keep.OBJECT),) and s.in_body


def test_what_stands_left_of_an_object_that_lives_on_keeps_its_turn() -> None:
    pick = func("pick", ("n", I32), ("p", REF), result=REF, body=(Return(read("p")),))
    fn, r = answers(code(Store(Q, to(pick, of(SAY), lend("h", new(1)))), put("*q.n"), h=C, q=REF),
                    pick)
    # The object does nothing that can be noticed, so what stands left of it may wait.
    assert [k for _, k in r.saves[fn.statements[0].number].operands] == [Keep.OBJECT]
    value = call(C_INIT.id, of(SAY), text("x"), new=True)
    fn, r = answers(code(Store(Q, to(pick, of(SAY), lend("h", value))), put("*q.n"), h=C, q=REF),
                    pick)
    s = r.saves[fn.statements[0].number]
    assert [k for _, k in s.operands] == [Keep.VALUE, Keep.OBJECT] and s.in_body


def test_an_object_of_one_way_through_the_function_may_be_missing() -> None:
    fn, r = answers(code(
        If(YES, (Store(Q, lend("h")),), (Store(Q, lend("k")),)), put("*q.n"), h=C, k=C, q=REF))
    first = fn.statements[0].number
    assert dict(r.slots) == {
        "h": Slot(BodyId(), 0, first, optional=True), "q": Slot(BodyId(), 1, first),
        "k": Slot(BodyId(), 2, first, optional=True)}


def test_an_object_that_may_be_missing_is_made_where_it_is_used() -> None:
    """Its place is there before, so nothing stands before the statement for it."""
    fn, r = answers(code(If(YES, (Store(Q, to(SAME, lend("h"))),)), run(RESET, read("q")),
                         h=C, q=REF))
    assert r.slots["h"].optional and not any(s.operands for s in r.saves.values())
    # Where it has to be made early, a reference to it is kept.
    fn, r = answers(code(If(YES, (Store(Q, to(SAME, to(NOISY, lend("h")))),)),
                         ExprStmt(to(PAIR, to(NOISY, read("q")), to(NOISY, read("q")))),
                         h=C, q=REF))
    assert [k for s in r.saves.values() for _, k in s.operands] == [Keep.REF]


def test_a_named_object_that_another_name_takes_out_of_its_list() -> None:
    fn, r = answers(code(Store(Q, read("p")), If(YES, (make("a"), Store(Q, borrow("a")))),
                         put("*q.n"), params=(("p", REF),), a=C, q=REF))
    assert r.slots["a"] == Slot(BodyId(), 1, fn.statements[0].number, optional=True)


def test_an_object_has_its_place_before_the_first_that_names_it() -> None:
    use = Store(Q, borrow("a")), put("*q.n")
    fn, r = answers(code(If(YES, (make("a"),)), If(YES, use), put("*q.n"), a=C, q=REF))
    assert r.slots["a"] == Slot(BodyId(), 0, fn.statements[0].number, optional=True)
    fn, r = answers(code(put("a.n"), make("a"), a=C))
    assert r.slots["a"] == Slot(BodyId(), 0, fn.statements[0].number, optional=True)


def test_a_field_names_its_object() -> None:
    for use in (put("a.n"), ExprStmt(get("a.n"))):
        fn, r = answers(code(If(YES, (make("a"),)), use, a=C))
        assert r.slots["a"] == Slot(BodyId(), 0, fn.statements[0].number, optional=True)


def test_what_is_declared_first_is_the_first() -> None:
    fn, r = answers(code(Store(Q, read("p")), Store(Local("n"), num(1)),
                         If(YES, (make("a"), Store(Q, borrow("a")))), put("*q.n"),
                         params=(("p", REF),), a=C, q=REF, n=I32))
    assert [(n, s.position) for n, s in r.slots.items()] == [("q", 0), ("a", 1), ("n", 2)]


def test_the_other_part_of_an_if_is_no_way_out() -> None:
    fn, r = answers(code(If(YES, (), (make("a"), Store(Q, borrow("a")), put("*q.n"))), a=C, q=REF))
    branch = fn.statements[0]
    assert r.slots["a"] == Slot(BodyId(branch.number, BodyPart.ELSE), 0,
                                branch.orelse[0].number, starts=True)


def test_a_new_object_in_each_round() -> None:
    fn, r = answers(code(While(YES, (Store(Q, lend("h")), put("*q.n"))), h=C, q=REF))
    loop = fn.statements[0]
    assert r.slots["h"] == Slot(BodyId(loop.number), 0, loop.body[0].number, starts=True)
    # One place outside of the loop, if something names it there.
    for inside in ((Store(Q, lend("h")),), (If(YES, (Store(Q, lend("h")),)),),
                   (make("h"), Store(Q, borrow("h")))):
        fn, r = answers(code(While(YES, inside), put("*q.n"), h=C, q=REF))
        assert r.slots["h"] == Slot(BodyId(), 0, fn.statements[0].number, optional=True)
    # Also where the name that is needed later is another one.
    rounds = While(YES, (Store(Q, lend("h")), put("*q.n"), Store(Local("r"), read("q"))))
    fn, r = answers(code(rounds, put("*r.n"), h=C, q=REF, r=REF))
    assert r.slots["h"] == Slot(BodyId(), 0, fn.statements[0].number, optional=True)
    # The condition of a loop runs in each round, too.
    turn = Block((Store(Q, lend("h")),), less(get("*q.n"), num(1)))
    fn, r = answers(code(While(turn, ()), put("*q.n"), h=C, q=REF))
    assert r.slots["h"] == Slot(BodyId(), 0, fn.statements[0].number, optional=True)
    fn, r = answers(code(While(turn, ()), h=C, q=REF))
    assert r.slots["h"].body == BodyId(fn.statements[0].cond.number) and r.slots["h"].starts
    # Outside of an inner loop and inside an outer one.
    fn, r = answers(code(While(YES, (While(YES, (Store(Q, lend("h")),)), put("*q.n"))), h=C,
                         q=REF))
    loop = fn.statements[0]
    assert r.slots["h"] == Slot(BodyId(loop.number), 0, loop.body[0].number, optional=True)


def test_a_name_for_a_part_keeps_the_place_of_the_round() -> None:
    """The place is that of the whole object, outside of the loop as the name is."""
    loop = While(YES, (make("o", new_o()), Store(Q, part("o.j"))))
    fn, r = answers(code(loop, put("*q.n"), o=O, q=REF))
    assert r.slots["o"] == Slot(BodyId(), 0, fn.statements[0].number, optional=True)


USES = func("uses", result=I32, body=(Return(get("@gc.n")),))


def test_a_variable_that_only_the_module_names_is_like_a_local() -> None:
    fn, r = answers(in_module(While(YES, (Store(GC, lend("h")), put("@gc.n"))), h=C))
    loop = fn.statements[0]
    assert dict(r.slots) == {
        "h": Slot(BodyId(loop.number), 0, loop.body[0].number, starts=True)}
    fn, r = answers(in_module(If(YES, (Store(GC, lend("h")),)), put("@gc.n"), h=C))
    assert dict(r.slots) == {"h": Slot(BodyId(), 0, fn.statements[0].number, optional=True)}
    fn, r = answers(in_module(While(YES, (Store(GC, lend("h")),)), put("@gc.n"), h=C))
    assert dict(r.slots) == {"h": Slot(BodyId(), 0, fn.statements[0].number, optional=True)}


def test_what_a_variable_of_the_module_hands_on_lives_as_long_as_the_next_name() -> None:
    loop = While(YES, (Store(GC, lend("h")), Store(Q, Read(GC))))
    fn, r = answers(in_module(loop, put("*q.n"), h=C, q=REF))
    assert r.slots["h"] == Slot(BodyId(), 0, fn.statements[0].number, optional=True)


def test_a_part_is_there_as_long_as_the_object_around_it() -> None:
    fn, r = answers(code(If(YES, (make("o", new_o()), Store(Q, part("o.i")))), put("*q.n"), o=O,
                         q=REF))
    first = fn.statements[0]
    assert r.slots["o"] == Slot(BodyId(), 0, first.number, optional=True)


def test_an_object_that_a_function_can_reach_is_there_for_good() -> None:
    for store in (Store(GC, lend("h")), Store(GC, to(SAME, lend("h")))):
        fn, r = answers(in_module(If(YES, (store,)), h=C), USES)
        branch = fn.statements[0]
        assert dict(r.slots) == {"h": Slot(BodyId(branch.number, BodyPart.THEN), 0,
                                           branch.then[0].number, starts=True, static=True)}


def test_a_place_for_good_is_filled_in_each_round() -> None:
    """Even where no other name in the module's code outlives the loop: with `starts` alone the
    object of the first round would be the one of all."""
    fn, r = answers(in_module(While(YES, (If(YES, (Store(GC, lend("h")),)),)), h=C), USES)
    branch = fn.statements[0].body[0]
    assert dict(r.slots) == {"h": Slot(BodyId(branch.number, BodyPart.THEN), 0,
                                       branch.then[0].number, optional=True, static=True)}
    # The condition of a loop runs in each round, too.
    turn = Block((Store(GC, lend("h")),), less(get("@gc.n"), num(1)))
    fn, r = answers(in_module(While(turn, ()), h=C), USES)
    assert r.slots["h"].optional and r.slots["h"].static and not r.slots["h"].starts


# ------------------------------------------------------------- what is saved

def saved(fn: FunctionDecl, *more: FunctionDecl) -> list[tuple[str, Keep]]:
    """What is saved in all of a function, each by a word for it, in the order it runs."""
    fn, r = answers(fn, *more)
    nodes = {n.number: n for n in walk(fn.statements) if isinstance(n, Value)}

    def word(n: object) -> str:
        if isinstance(n, Block):
            return n.value.place.name
        if isinstance(n, Call):
            return n.target.func.name
        assert isinstance(n, Read) and isinstance(n.place, Field)
        return n.place.name
    return [(word(nodes[k]), how) for s in r.saves.values() for k, how in s.operands]


def test_a_text_of_an_object_that_a_call_changes_is_saved() -> None:
    before, one = (make("a"), make("b")), {"a": C, "b": C}
    show = func("show2", ("s", STR), ("n", I32), result=I32, body=(Return(read("n")),))
    change = func("change", ("p", REF), result=I32, body=(run(RENAME, read("p")), Return(num(1))))
    for name, want in (("a", [("name", Keep.OWN)]), ("b", [])):
        call_ = to(show, get("a.name"), to(change, borrow(name)))
        assert saved(code(*before, ExprStmt(call_), **one), show, change) == want
    bump = to(MIX, borrow("a"), borrow("a"))
    assert saved(code(*before, ExprStmt(add(get("a.n"), bump)), **one)) == [("n", Keep.VALUE)]


def test_a_text_that_the_called_function_itself_changes_is_saved() -> None:
    """The function still looks at it, whatever it has changed before."""
    pass_ = func("renames", ("p", REF), ("s", STR), body=(run(RENAME, read("p")),))
    a_text = ExprStmt(to(pass_, borrow("a"), get("a.name")))
    assert saved(code(make("a"), a_text, a=C), pass_) == [("name", Keep.OWN)]
    b_text = ExprStmt(to(pass_, borrow("a"), get("b.name")))
    assert saved(code(make("a"), make("b"), b_text, a=C, b=C), pass_) == []


def test_a_saved_reference_needs_its_new_object_before_it() -> None:
    pair = to(PAIR, to(NOISY, lend("h")), to(NOISY, lend("k")))
    assert saved(code(ExprStmt(pair), h=C, k=C)) == [("h", Keep.OBJECT), ("noisy", Keep.REF)]
    # As the object that a method is called on.
    meets = method("meets", ("other", REF), result=I32, body=(Return(of(SAY)),))
    met = to(meets, to(NOISY, lend("h")), to(NOISY, lend("k")))
    assert saved(code(ExprStmt(met), h=C, k=C), meets) == [
        ("h", Keep.OBJECT), ("noisy", Keep.REF)]
    # Through two calls, and one that is no new object.
    pair = to(PAIR, to(SAME, to(NOISY, lend("h"))), to(NOISY, borrow("a")))
    assert saved(code(make("a"), ExprStmt(pair), a=C, h=C)) == [
        ("h", Keep.OBJECT), ("itself", Keep.REF)]
    # A reference to an object in it.
    inner = func("inner", ("o", OUTER), result=REF, body=(
        ExprStmt(of(SAY)), Return(part("*o.i"))))
    pair = to(PAIR, to(inner, lend("h", new_o())), to(NOISY, borrow("a")))
    assert saved(code(make("a"), ExprStmt(pair), a=C, h=O), inner) == [
        ("h", Keep.OBJECT), ("inner", Keep.REF)]


def test_a_new_object_whose_making_can_be_noticed_is_saved_itself() -> None:
    noisy = call(C_INIT.id, of(SAY), text("x"), new=True)
    pair = to(PAIR, lend("h", noisy), to(NOISY, borrow("a")))
    assert saved(code(make("a"), ExprStmt(pair), a=C, h=C)) == [("h", Keep.OBJECT)]


def test_what_is_saved_in_a_condition_or_a_right_side_stays_there() -> None:
    """It runs again in each round, and only where the left side does not decide."""
    small = func("small", ("a", REF), ("b", REF), result=BOOL, body=(Return(YES),))
    asked = to(small, to(NOISY, lend("h")), to(NOISY, lend("k")))
    fn, r = answers(code(While(both(less(num(1), num(2)), asked), ()), h=C, k=C), small)
    loop = fn.statements[0]
    kept = [k for _, k in r.saves[loop.cond.b.number].operands]
    assert kept == [Keep.OBJECT, Keep.REF]
    assert not r.saves[loop.cond.number].operands
    assert not any(s.in_body for s in r.saves.values())
    fn, r = answers(code(While(asked, ()), h=C, k=C), small)
    s = r.saves[fn.statements[0].cond.number]
    assert [k for _, k in s.operands] == [Keep.OBJECT, Keep.REF] and not s.in_body


def test_only_a_reference_needs_what_is_saved_before_the_statement() -> None:
    first = func("first", ("a", REF), ("n", I32), result=REF, body=(Return(read("a")),))
    value = to(first, to(NOISY, borrow("a")), of(SAY))
    for s, outside in ((Store(Q, value), True), (ExprStmt(value), True),
                       (Store(Local("n"), Read(Field(Pointee(value), "n"))), False)):
        fn, r = answers(code(make("a"), s, a=C, q=REF, n=I32), first)
        s = r.saves[fn.statements[1].number]
        assert s.operands and s.in_body is outside


RESTORE = method("restore", result=REF, body=(
    put("*self.n", 9), Store(at("*self.name"), text("new")), Return(read("self"))))


def test_a_call_in_the_place_of_a_store_runs_after_the_value() -> None:
    place = Pointee(to(RESTORE, borrow("a")))
    before = make("a"), make("b")
    for s, want in (
            (Store(Field(place, "name"), get("a.name")), [("name", Keep.OWN)]),
            (Store(Field(place, "n"), get("a.n")), [("n", Keep.VALUE)]),
            (Store(Field(place, "name"), get("b.name")), []),
            (Store(Field(place, "n"), of(SAY)), [])):
        assert saved(code(*before, s, a=C, b=C), RESTORE) == want
    # `p.restore().name += p.name`: the object is found first.
    longer = Store(at("*h.name"), join(get("*h.name"), get("a.name")))
    body = make("a"), Store(Local("h"), to(RESTORE, borrow("a"))), longer
    assert saved(code(*body, a=C, h=REF), RESTORE) == [("name", Keep.OWN)]


def test_an_object_that_is_handed_over_goes_when_the_function_runs() -> None:
    """Another name for it can still be used by the operands after it."""
    before = make("a"), Store(Q, borrow("a"))
    kept = ExprStmt(to(KEEP, move("a"), get("*q.name")))
    assert saved(code(*before, kept, a=C, q=REF)) == [("name", Keep.OWN)]
    count = func("count", ("p", C), ("n", I32))
    counted = ExprStmt(to(count, move("a"), to(LOOKS, read("q"))))
    assert saved(code(*before, counted, a=C, q=REF), count) == []


def test_a_copy_is_made_in_its_turn() -> None:
    count = func("count", ("p", C), ("n", I32))
    change = method("change", result=I32, body=(put("*self.n", 9), Return(num(1))))
    fn, r = answers(code(make("a"), ExprStmt(to(count, copy(borrow("a")), to(change, borrow("a")))),
                         a=C), count, change)
    assert [k for _, k in r.saves[fn.statements[1].number].operands] == [Keep.OBJECT]


# -------------------------------------------------------- which texts are looked at

def looked(fn: FunctionDecl, *more: FunctionDecl) -> Storage:
    return answers(fn, *more)[1].storage["s"]


S = Store(Local("s"), get("a.name"))
SHOWS = ExprStmt(to(SHOW, read("s")))


@pytest.mark.parametrize("after, how", [
    ((), VIEW),
    ((put("a.n"),), VIEW),
    ((run(RESET, borrow("a")),), VIEW),
    ((run(RENAME, borrow("b")),), VIEW),
    ((run(RENAME, borrow("a")),), OWN),
    ((run(RENAME, read("q")),), OWN),
    ((Store(at("a.name"), text("t")),), OWN),
    ((ExprStmt(to(KEEP, move("a"), text("t"))),), OWN),
    ((make("c", move("a")),), OWN),
    ((make("c", copy(borrow("a"))),), VIEW),
    ((If(YES, (run(RENAME, borrow("a")),)),), OWN),
])
def test_a_text_of_an_object_is_looked_at_while_nothing_changes_it(
        after: tuple[Stmt, ...], how: Storage) -> None:
    fn = code(make("a"), make("b"), Store(Q, borrow("a")), run(RENAME, borrow("a")), S, *after,
              SHOWS, a=C, b=C, c=C, q=REF, s=STR)
    assert looked(fn) is how


def test_a_text_of_what_is_given() -> None:
    params = ("p", REF), ("x", REF)
    s = Store(Local("s"), get("*p.name"))
    assert looked(code(s, SHOWS, params=params, s=STR)) is VIEW
    assert looked(code(s, run(RENAME, read("x")), SHOWS, params=params, s=STR)) is OWN
    assert looked(code(s, ExprStmt(of(ANY)), SHOWS, params=params, s=STR)) is OWN


def test_a_text_outlives_no_object_it_is_in() -> None:
    def s(of: Value) -> Store:
        return Store(Local("s"), Read(Field(Pointee(of), "name")))
    assert looked(code(s(lend("h")), SHOWS, h=C, s=STR)) is OWN
    assert looked(code(s(to(SAME, lend("h"))), SHOWS, h=C, s=STR)) is OWN
    assert looked(code(make("a"), If(YES, (S, SHOWS)), a=C, s=STR)) is VIEW
    assert looked(code(If(YES, (make("a"), S)), SHOWS, a=C, s=STR)) is OWN
    assert looked(code(make("a"), s(to(SAME, borrow("a"))), SHOWS, a=C, s=STR)) is VIEW


# --------------------------------------------------------- which texts are handed over

def handed(fn: FunctionDecl, *more: FunctionDecl) -> tuple[list[bool], list[tuple[str, Keep]]]:
    return list(answers(fn, *more)[1].moves.values()), saved(fn, *more)


def longer(place: str, value: Value) -> Store:
    return Store(at(place), join(get(place), value))


def test_a_field_that_gets_the_result_hands_its_text_over() -> None:
    before, one = (make("a"), make("b")), {"a": C, "b": C}
    params = ("x", REF), ("y", REF)
    assert handed(code(*before, longer("a.name", text("t")), **one)) == ([True], [])
    assert handed(code(*before, longer("a.name", get("b.name")), **one)) == ([True], [])
    assert handed(code(longer("*x.name", text("t")), params=params)) == ([True], [])
    # `y` may be `x`: its text is saved, one copy.
    assert handed(code(longer("*x.name", get("*y.name")), params=params)) == (
        [True], [("name", Keep.OWN)])
    # The same text twice: it would be copied in any case.
    assert handed(code(longer("*x.name", get("*x.name")), params=params)) == ([False], [])


def test_a_store_to_a_field_takes_a_variable_over() -> None:
    a, new = Local("a"), Store(Local("a"), join(read("x"), text("!")))
    p, params = ("p", REF), (("p", REF), ("x", STR))

    def last(*body: Stmt, **more: Type) -> bool:
        return handed(code(new, *body, params=params, a=STR, **more))[0][-1]

    assert last(put("*p.name", read("a")))
    # Whoever finds the place reads it, too.
    pick = func("pick", p, ("s", STR), result=REF, body=(Return(read("p")),))
    to_it = Store(Field(Pointee(to(pick, read("p"), read("a"))), "name"), read("a"))
    assert handed(code(new, to_it, params=params, a=STR), pick)[0][-1] is False
    # What finds the place stores to the variable: the text is saved, by a copy.
    fn = code(new, Store(Field(Pointee(Block((Store(a, join(read("x"), text("?"))),),
                                             read("p"))), "name"), read("a")), params=params, a=STR)
    fn, r = answers(fn)
    [(_, number_)] = reads_given(fn)
    assert [n for s in r.saves.values() for n, _ in s.operands] == [number_]
    assert r.moves[number_] is False


def test_a_field_of_what_is_given_keeps_its_text_where_the_result_goes_elsewhere() -> None:
    params = ("x", REF), ("y", REF)
    for s in (Store(at("*y.name"), join(get("*x.name"), text("t"))),
              Store(at("*x.name"), join(join(get("*x.name"), text("t")), text("u"))),
              ExprStmt(to(SHOW, join(get("*x.name"), text("t"))))):
        assert False in handed(code(s, params=params))[0]
    # The place is found by a call each time, which may find another one.
    there = Field(Pointee(to(SAME, read("x"))), "name")
    assert handed(code(Store(there, join(Read(there), text("t"))), params=params))[0] == [False]


def test_a_field_that_the_other_operand_changes_is_saved_and_kept() -> None:
    change = method("change", result=STR, body=(
        Store(at("*self.name"), text("new")), Return(text("t"))))
    fn = code(make("a"), longer("a.name", to(change, borrow("a"))), a=C)
    assert handed(fn, change) == ([False], [("name", Keep.OWN)])


# ----------------------------------------------------------- which stores lead

def leading(*body: Stmt, more: tuple[FunctionDecl, ...] = (), **locals: Type) -> int:
    init = replace(C_INIT, body=body, locals=tuple(LocalDecl(n, t) for n, t in locals.items()))
    fn, r = answers(init, *more)
    assert r.leading == tuple(s.number for s in fn.statements[:len(r.leading)])
    return len(r.leading)


N, NAME = put("*self.n", read("n")), Store(at("*self.name"), read("name"))


def test_the_first_stores_of_a_constructor_lead() -> None:
    assert leading(N, NAME) == 2
    assert leading(N, NAME, put("*self.n", 3)) == 2
    assert leading(N, ExprStmt(of(SAY)), NAME) == 1
    assert leading(ExprStmt(of(SAY)), N, NAME) == 0
    assert leading(If(YES, (N,)), NAME) == 0
    assert leading(NAME, N) == 0
    # A field that no statement of its own stores is passed over.
    assert leading(NAME) == 1
    assert leading(NAME, If(YES, (N,))) == 1
    assert leading(put("*self.n", of(SAY)), NAME) == 2
    assert answers(code())[1].leading is None


def test_a_leading_store_reads_only_what_is_there() -> None:
    init = replace(C_INIT, body=(N, NAME))
    assert init.statements == C_INIT.statements
    twice = put("*self.n", add(read("n"), num(1)))
    long = method("long", result=STR, body=(Return(text("t")),))
    assert leading(twice, Store(at("*self.name"), join(read("name"), text("x")))) == 2
    assert leading(put("*self.n", get("*self.n")), NAME) == 0
    # Somebody else gets hold of the object.
    assert leading(N, Store(at("*self.name"), to(long, read("self"))), more=(long,)) == 1


def test_a_store_reads_a_field_before_it() -> None:
    p = program()
    two = replace(p.classes[1], fields=(FieldDecl("n", I32), FieldDecl("m", I32)))
    init = replace(next(x for x in p.functions if x.id.owner == "D"), body=(
        put("*self.n", read("n")), put("*self.m", get("*self.n"))))
    p = replace(p, classes=(p.classes[0], two, *p.classes[2:]), functions=tuple(
        number(init) if x.id == init.id else x for x in p.functions))
    assert len(analyze(p).results[init.id].leading) == 2


@pytest.mark.parametrize("start, order, stores, leads", [
    # `m` has its default where it stands before `n`, which reads it.
    (num(7), "mn", ("n",), 1), (None, "mn", ("n",), 0), (num(7), "nm", ("n",), 0),
    # What is stored replaces the default, so no value of its own can read it.
    (num(7), "mn", ("m",), 0), (num(7), "mn", ("n", "m"), 0),
])
def test_a_store_reads_a_default(start: Literal | None, order: str, stores: tuple[str, ...],
                                 leads: int) -> None:
    p = program()
    known = {"n": FieldDecl("n", I32), "m": FieldDecl("m", I32, start)}
    init = number(replace(next(x for x in p.functions if x.id.owner == "D"), body=tuple(
        put(f"*self.{name}", get("*self.m")) for name in stores)))
    p = replace(p, classes=(p.classes[0], replace(p.classes[1], fields=tuple(
        known[name] for name in order)), *p.classes[2:]), functions=tuple(
        init if x.id == init.id else x for x in p.functions))
    assert len(analyze(p).results[init.id].leading) == leads


@pytest.mark.parametrize("second, yes", [
    (new(3), True), (call(C_INIT.id, get("*self.i.n"), get("*self.i.name"), new=True), True),
    (copy(part("*self.i")), True), (copy(to(SAME, part("*self.i"))), True),
    (call(C_INIT.id, get("*self.j.n"), text("x"), new=True), False),
    (call(C_INIT.id, to(PEEK, read("self")), text("x"), new=True), False),
    (copy(to(SAME, part("*self.j"))), False),
])
def test_a_store_reads_what_is_in_an_object_before_it(second: Value, yes: bool) -> None:
    init = replace(O_INIT, body=(O_INIT.statements[0], Store(at("*self.j"), second)))
    fn, r = answers(init, PEEK)
    assert r.leading == tuple(s.number for s in fn.statements[:1 + yes])


def test_a_store_that_needs_a_statement_or_a_copied_parameter_does_not_lead() -> None:
    two = func("two2", ("a", I32), ("b", I32), result=I32, body=(Return(read("a")),))
    assert leading(put("*self.n", to(two, of(SAY), of(SAY))), NAME, more=(two,)) == 0
    assert leading(N, NAME, Store(Local("name"), join(read("name"), text("x")))) == 1
    steps = Block((ExprStmt(of(SAY)),), num(1))
    assert leading(put("*self.n", steps), NAME) == 0
    # A new object in place is no statement.
    assert leading(put("*self.n", to(LOOKS, lend("h"))), NAME, h=C) == 2


# ------------------------------------------------------------------ the rest

def test_the_lines_of_stores_to_fields_are_told() -> None:
    fn = code(make("a"), put("a.n"), put("*p.n"), Store(G, num(1)), params=(("p", REF),), a=C)
    p = program(*MORE, fn)
    fn = p.functions[-1]
    lines = {s.number: 10 + k for k, s in enumerate(fn.statements)}
    p = replace(p, functions=(*p.functions[:-1], replace(fn, lines=lines)))
    assert summarize(p)[fn.id].lines == {
        (AnyPath(C.id, "n"), Change.REPLACES, 12), (Path(G), Change.REPLACES, 13)}


def test_a_body_with_objects_as_blocks() -> None:
    p = program(*MORE, code(
        Store(Q, to(SAME, lend("h"))), put("*q.n", get("*q.n")), make("a", copy(read("q"))),
        ExprStmt(to(KEEP, move("a"), text("t"))), h=C, q=REF, a=C))
    shown = to_text(p, analyze(p).bodies[-1])
    for line in ("h = move ", "borrow h", "q = read ", ").n = read ", "copy read ", "move a"):
        assert line in shown, shown


# `choose(p, say(), say()).name`: the second operand is saved.
CHOOSE = func("choose", ("p", REF), ("k", I32), ("m", I32), result=REF, body=(Return(read("p")),))
PICKED = Read(Field(Pointee(to(CHOOSE, read("p"), of(SAY), of(SAY))), "name"))


def test_what_is_saved_for_a_view_stands_before_the_statement() -> None:
    keeps, given = Store(Local("s"), PICKED), (("p", REF),)
    fn, r = answers(code(keeps, ExprStmt(of(SAY)), params=given, s=STR), CHOOSE)
    assert r.storage["s"] is VIEW
    saves = r.saves[fn.statements[0].number]
    assert saves.in_body and [keep for _, keep in saves.operands] == [Keep.VALUE]
    # A parameter that only looks is no other thing.
    fn, r = answers(code(keeps, params=(*given, ("s", STR))), CHOOSE)
    assert r.storage["s"] is VIEW and r.saves[fn.statements[0].number].in_body


def test_so_does_what_is_saved_for_a_hidden_variable() -> None:
    # As the middle of a chained comparison, which is read once.
    hidden, shown = Local("_h0"), less(to(SHOW, read("_h0")), num(1))
    chain = Block((Store(hidden, PICKED),), both(shown, shown))
    for s in (ExprStmt(chain), While(chain, (put("*p.name", text("another")),))):
        fn, r = answers(code(s, params=(("p", REF),), _h0=STR), CHOOSE)
        assert r.storage["_h0"] is VIEW
        saves = r.saves[number_of(fn, lambda n: isinstance(n, Store) and n.place == hidden)]
        assert saves.in_body and [keep for _, keep in saves.operands] == [Keep.VALUE]


def test_what_is_saved_for_a_copy_stays_inside() -> None:
    body = (Store(Local("s"), PICKED), put("*p.name", text("another")), run(SHOW, read("s")))
    fn, r = answers(code(*body, params=(("p", REF),), s=STR), CHOOSE)
    assert r.storage["s"] is OWN
    saves = r.saves[fn.statements[0].number]
    assert saves.operands and not saves.in_body
    # So does what a field gets, which holds its value.
    fn, r = answers(code(put("*p.name", PICKED), params=(("p", REF),)), CHOOSE)
    saves = r.saves[fn.statements[0].number]
    assert saves.operands and not saves.in_body


@pytest.mark.parametrize("body, what", [
    ((make("a"), make("a")), "an object in the place of another one"),
    ((Store(Local("x"), new()),), "an assignment to the parameter x"),
    ((Store(Local("p"), lend("h")),), "an assignment to the parameter p"),
    ((Store(Pointee(read("p")), new()),), "an object in the place of another one"),
])
def test_what_no_pass_knows_yet(body: tuple[Stmt, ...], what: str) -> None:
    fn = code(*body, params=(("p", REF), ("x", C)), a=C, h=C, q=REF)
    assert gaps(fn) == [what]


def test_a_class_with_references_in_it_is_refused() -> None:
    p = program(code(make("a", new_d()), a=D))
    c, d, o = p.classes
    for bad in (replace(d, fields=(*d.fields, FieldDecl("c", Ref(C)))), replace(d, value=True)):
        with pytest.raises(Gaps, match="the type D|a value of the type D"):
            analyze(replace(p, classes=(c, bad, o)))
    # Nor one with an object of such a class in it.
    p = program(code(make("o", new_o()), o=O))
    with pytest.raises(Gaps, match="the type O"):
        analyze(replace(p, classes=(replace(c, fields=(*c.fields, FieldDecl("d", OTHER))), d, o)))


def test_the_value_that_a_place_is_found_by() -> None:
    chain = to(SAME, read("p"))
    assert values_in(Field(Pointee(chain), "n")) == (chain,) == values_in(Pointee(chain))
    assert values_in(Field(Local("a"), "n")) == () == values_in(GC)


def test_a_new_object_that_is_only_lent() -> None:
    assert new_object(lend("h")) == make("h")
    for v in (borrow("h"), Block((make("h"), make("k")), borrow("h")),
              Block((make("h"),), borrow("k")), Block((ExprStmt(num(1)),), borrow("h"))):
        assert new_object(v) is None


def test_the_list_around_two_places() -> None:
    """In trees of lists as deep as an `elif` chain makes them, and in bushy ones."""
    r = Random(0)
    for deep in (0.95, 0.5) * 10:
        found = _Slots(Typing(index_of(program()), code()))
        ids, around = [BodyId()], {}
        for number in range(1, 80):
            found.here = ids[-1] if r.random() < deep else r.choice(ids)
            # The statement with a list comes before what is in the list.
            found.now = number
            ids.append(BodyId(number))
            around[ids[-1]] = found.here, number
            found.enter(ids[-1], False)
        for _ in range(100):
            a, b = (_Lives(r.choice(ids), r.randrange(100, 200), False) for _ in range(2))
            outer, (body, at) = {a.body: a.at}, a[:2]
            while body in around:
                body, at = around[body]
                outer[body] = at
            body, at = b[:2]
            while body not in outer:
                body, at = around[body]
            assert found.around_both(a, b) == _Lives(body, min(at, outer[body]), False)
