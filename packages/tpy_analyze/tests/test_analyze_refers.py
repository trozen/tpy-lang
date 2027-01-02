"""What the references of a function may refer to, and what follows for two pieces of code: may
they be about the same object."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import Any

import pytest

from analyze_samples import ANY, SAY, effects, f, less, native, of
from object_samples import (
    C, C_INIT, CHAIN, D, GC, LOOKS, MIX, O, OTHER, OUTER, REF, RENAME, RESET, SAME, THAT, at,
    copy, function, get, in_module, lend, make, method, move, new, new_d, new_o, part, program,
    put, run, to,
)
from thir_samples import UNIT, borrow, call, func, num, read, target_of, text
from tpy_analyze import summarize
from tpy_analyze.does import NOTHING, Does, Doing
from tpy_analyze.refers import set_bits
from tpy_analyze.summaries import summaries
from tpy_thir import (
    AnyPath, Call, Change, ClassType, ExprStmt, FieldDecl, FunctionDecl, If, Local, ParamDecl, Path,
    Program, Read, Ref, Return, Stmt, Store, Type, Value, index_of, walk,
)


def known(p: Program) -> Doing:
    index = index_of(p)
    doing = Doing(p, index)
    summaries(index.written, doing)
    return doing


def may_be(name: str, *functions: FunctionDecl) -> set[str]:
    """What the reference `name` may refer to: objects by the name of their variable, "given",
    and "module" for what a variable of the module may refer to. Asked of the last function."""
    p = program(*functions)
    doing, fn = known(p), p.functions[-1]
    here, shared = doing.refers(fn), doing.shared
    words = {set_bits(o & ~shared.all)[0]: n for n, o in here.objects.items()}
    for c in shared.first:
        words[set_bits(shared.an_object(c))[0]] = "given"
        words[set_bits(shared.of_module(c))[0]] = "module"
    for n, o in here.objects.items():
        t = target_of(here.typing.locals[n])
        for field, c in doing.index.object_fields[t.id]:
            words[set_bits(shared.in_field(o & ~shared.all, t.id, field, c))[0]] = f"{n}.{field}"
    return {words[k] for k in set_bits(here.names[name])}


def meet(first: Stmt | Value, second: Stmt | Value, *functions: FunctionDecl,
         before: tuple[Stmt, ...] = (), params: tuple[tuple[str, Type], ...] = (),
         **locals: Type) -> bool:
    """Whether the order of the two can be noticed. `before`: what else the function does."""
    body = [*before, *(x if isinstance(x, Stmt) else ExprStmt(x) for x in (first, second))]
    p = program(*functions, f(*body, result=UNIT, params=params, **locals))
    doing, fn = known(p), function(p)
    here = doing.refers(fn)

    def does(s: Stmt) -> Does:
        out = NOTHING
        for n in walk(s):
            out |= doing.of_node(n, here)
        return out
    a, b = (does(s) for s in fn.statements[-2:])
    assert doing.conflict(a, b, here) == doing.conflict(b, a, here)
    return doing.conflict(a, b, here)


# ----------------------------------------------------- what a name may refer to

def refers(name: str, *body: Stmt, params: tuple[tuple[str, Type], ...] = (),
           **locals: Type) -> set[str]:
    return may_be(name, f(*body, result=UNIT, params=params, **locals))


def test_a_name_for_a_variable_and_for_another_name() -> None:
    body = (make("a"), make("b"), Store(Local("q"), borrow("a")), Store(Local("r"), read("q")))
    locals = {"a": C, "b": C, "q": REF, "r": REF}
    assert refers("q", *body, **locals) == {"a"}
    assert refers("r", *body, **locals) == {"a"}


def test_a_name_for_many_objects_that_are_stored_anywhere() -> None:
    # `q = a; r = q; q = new; r.n`: `r` is `a` only, but there is one answer for the function.
    body = (make("a"), Store(Local("q"), borrow("a")), Store(Local("r"), read("q")),
            Store(Local("q"), lend("h")),
            If(less(get("a.n"), num(3)), (Store(Local("r"), read("x")),)))
    locals = {"a": C, "h": C, "q": REF, "r": REF}
    assert refers("q", *body, params=(("x", REF),), **locals) == {"a", "h"}
    assert refers("r", *body, params=(("x", REF),), **locals) == {"a", "h", "given"}


@pytest.mark.parametrize("turn", [1, -1])
def test_names_that_get_each_other_are_passed_on_until_nothing_changes(turn: int) -> None:
    chain = [Store(Local(a), read(b)) for a, b in ("rq", "sr", "ts", "qt")][::turn]
    body = (make("a"), Store(Local("q"), borrow("a")), *chain, Store(Local("s"), lend("h")))
    locals = {"a": C, "h": C, **dict.fromkeys("qrst", REF)}
    for name in "qrst":
        assert refers(name, *body, **locals) == {"a", "h"}


def test_what_a_call_gives_may_be_what_it_is_given() -> None:
    body = (make("a"), make("b"), make("d", new_d()),
            Store(Local("q"), to(SAME, to(SAME, borrow("a")))))
    assert refers("q", *body, a=C, b=C, d=D, q=REF) == {"a"}


def test_an_argument_of_another_class_is_not_what_a_call_gives() -> None:
    pick = func("pick", ("p", REF), ("d", OTHER), result=REF, body=(Return(read("p")),))
    body = (make("a"), make("d", new_d()), Store(Local("q"), to(pick, borrow("a"), borrow("d"))))
    assert may_be("q", pick, f(*body, result=UNIT, params=(), a=C, d=D, q=REF)) == {"a"}


def test_what_a_call_gives_may_be_the_modules_object() -> None:
    through = func("through", ("p", REF), result=REF, body=(Return(to(THAT, read("p"))),))
    for g in (THAT, through):
        body = (make("a"), Store(Local("q"), to(g, borrow("a"))))
        assert may_be("q", THAT, through, f(*body, result=UNIT, params=(), a=C, q=REF)) == {
            "a", "module"}


def test_a_function_that_reads_a_variable_of_another_class_gives_none_of_this_one() -> None:
    other = func("other", ("p", REF), result=REF, body=(
        ExprStmt(get("@gd.n")), Return(read("p"))))
    assert may_be("q", other, f(Store(Local("q"), to(other, read("x"))), result=UNIT,
                                params=(("x", REF),), q=REF)) == {"given"}


def test_self_is_new_in_a_constructor_only() -> None:
    init = replace(C_INIT, body=(*C_INIT.statements, Store(Local("q"), read("self"))),
                   locals=f(q=REF).locals)
    assert may_be("q", init) == {"self"}
    keep = method("keep", body=(Store(Local("q"), read("self")),))
    assert may_be("q", replace(keep, locals=f(q=REF).locals)) == {"given"}


def test_an_object_that_a_variable_of_the_module_gets_is_both() -> None:
    body = (Store(Local("q"), lend("h")), Store(GC, read("q")), Store(Local("r"), lend("k")))
    code = in_module(*body, h=C, k=C, q=REF, r=REF)
    code = replace(code, id=replace(code.id, name="f"))
    assert may_be("q", code) == {"h", "module"}
    assert may_be("r", code) == {"k"}


# --------------------------------------------------- what may be one object

TWO = (("p", REF), ("q", REF))


def test_two_parameters_may_be_one_object() -> None:
    assert meet(put("*p.n"), get("*q.n"), params=TWO)
    assert not meet(put("*p.n"), get("*q.name"), params=TWO)
    assert not meet(get("*p.n"), get("*q.n"), params=TWO)
    assert not meet(put("*p.n"), get("*q.n"), params=(("p", REF), ("q", OTHER)))


def test_two_objects_of_the_function_are_two() -> None:
    both = make("a"), make("b")
    assert not meet(put("a.n"), get("b.n"), before=both, a=C, b=C)
    assert meet(put("a.n"), get("a.n"), before=both, a=C, b=C)
    # What is given is not the function's own.
    assert not meet(put("a.n"), get("*p.n"), before=both, params=(("p", REF),), a=C, b=C)


def test_a_change_through_another_name() -> None:
    before = make("a"), make("b"), Store(Local("q"), borrow("a"))
    assert meet(put("*q.n"), get("a.n"), before=before, a=C, b=C, q=REF)
    assert not meet(put("*q.n"), get("b.n"), before=before, a=C, b=C, q=REF)
    assert not meet(put("*q.n"), get("a.name"), before=before, a=C, b=C, q=REF)


def test_a_method_that_changes_its_object() -> None:
    both = make("a"), make("b")
    assert meet(to(RESET, borrow("a")), get("a.n"), before=both, a=C, b=C)
    assert not meet(to(RESET, borrow("a")), get("a.name"), before=both, a=C, b=C)
    assert not meet(to(RESET, borrow("a")), get("b.n"), before=both, a=C, b=C)
    assert not meet(to(LOOKS, borrow("a")), get("a.n"), before=both, a=C, b=C)


def test_a_call_that_changes_one_of_two_arguments() -> None:
    """Each is taken as maybe the other one: the function has one answer for all it is given."""
    before = make("a"), make("b"), make("c")
    mix = to(MIX, borrow("a"), borrow("b"))
    assert meet(mix, get("a.n"), before=before, a=C, b=C, c=C)
    assert meet(mix, get("b.n"), before=before, a=C, b=C, c=C)
    assert not meet(mix, get("c.n"), before=before, a=C, b=C, c=C)


def test_an_object_that_is_handed_over_may_have_another_name() -> None:
    params = ("p", C), ("q", REF)
    assert meet(put("p.n"), get("*q.n"), params=params)
    assert meet(put("*q.n"), get("p.n"), params=params)
    assert not meet(put("p.n"), get("*q.name"), params=params)
    assert not meet(put("p.n"), get("*q.n"), params=(("p", C), ("q", OTHER)))


def test_what_is_given_may_be_the_modules_object() -> None:
    assert meet(put("@gc.n"), get("*p.n"), params=(("p", REF),))
    assert meet(put("*p.n"), get("@gc.n"), params=(("p", REF),))
    assert not meet(put("@gc.n"), get("*p.name"), params=(("p", REF),))
    assert not meet(put("@gc.n"), get("a.n"), before=(make("a"),), a=C)


def test_an_object_that_moves_away_is_written_and_a_copied_one_read() -> None:
    before, one = (make("a"),), {"a": C, "b": C}
    keep = func("keep", ("p", C))
    assert meet(to(keep, move("a")), get("a.name"), keep, before=before, a=C)
    assert not meet(to(keep, copy(borrow("a"))), get("a.name"), keep, before=before, a=C)
    assert meet(to(keep, copy(borrow("a"))), Store(get("a.name").place, get("b.name")), keep,
                before=(*before, make("b")), **one)
    assert meet(make("a"), get("a.n"), before=before, a=C)


def test_storing_a_reference_changes_no_object() -> None:
    before = make("a"), Store(Local("q"), borrow("a"))
    assert not meet(Store(Local("q"), borrow("a")), get("a.n"), before=before, a=C, q=REF)
    assert meet(Store(Local("q"), borrow("a")), get("*q.n"), before=before, a=C, q=REF)


def test_one_that_does_not_say_what_it_does() -> None:
    before = make("a"),
    assert meet(of(ANY), get("@gc.n"))
    assert meet(of(ANY), get("*p.n"), params=(("p", REF),))
    assert not meet(of(ANY), get("a.n"), before=before, a=C)


# ------------------------------------------------------ an object in another one

INNER = func("inner", ("o", OUTER), result=REF, body=(Return(part("*o.i")),))
CHANGE = func("change", ("o", OUTER), result=UNIT, body=(Store(at("*o.i.name"), text("z")),))


def test_a_name_for_a_part_of_an_object() -> None:
    body = make("o", new_o()), make("a"), Store(Local("q"), part("o.i"))
    locals = {"o": O, "a": C, "q": REF}
    assert refers("q", *body, **locals) == {"o.i"}
    assert refers("q", *body, Store(Local("q"), part("*x.j")), params=(("x", OUTER),),
                  **locals) == {"o.i", "given"}
    # What a call gives is somewhere in what it is given.
    body = *body[:2], Store(Local("q"), to(INNER, borrow("o")))
    assert may_be("q", INNER, f(*body, result=UNIT, params=(), **locals)) == {"o.i", "o.j"}


def test_a_part_of_the_modules_object() -> None:
    pick = func("pick", result=REF, body=(Return(part("@go.i")),))
    assert may_be("q", pick, f(Store(Local("q"), to(pick)), result=UNIT, params=(), q=REF)) == {
        "module"}
    # An object that a module can reach in part is one that it can reach.
    code = in_module(make("o", new_o()), Store(GC, part("o.i")), Store(Local("q"), part("o.j")),
                     Store(Local("r"), borrow("o")), o=O, q=REF, r=OUTER)
    code = replace(code, id=replace(code.id, name="f"))
    assert may_be("q", code) == {"o.j", "module"} and may_be("r", code) == {"o", "module"}


def test_an_object_is_all_that_is_in_it() -> None:
    before, one = (make("o", new_o()), make("a")), {"o": O, "a": C}
    other = Store(at("o.i"), new())
    assert meet(other, get("o.i.name"), before=before, **one)
    assert not meet(other, get("o.j.name"), before=before, **one)
    assert not meet(other, get("a.name"), before=before, **one)
    assert meet(make("o", new_o()), get("o.j.name"), before=before, **one)
    assert meet(copy(borrow("o")), Store(at("o.j.name"), text("z")), before=before, **one)
    assert not meet(copy(part("o.i")), Store(at("o.j.name"), text("z")), before=before, **one)


def test_a_call_that_changes_what_is_in_its_argument() -> None:
    before, one = (make("o", new_o()), make("a")), {"o": O, "a": C}
    assert meet(to(CHANGE, borrow("o")), get("o.i.name"), CHANGE, before=before, **one)
    assert not meet(to(CHANGE, borrow("o")), get("o.i.n"), CHANGE, before=before, **one)
    assert not meet(to(CHANGE, borrow("o")), get("a.name"), CHANGE, before=before, **one)
    # What is given a part cannot get at the rest.
    assert meet(to(RENAME, part("o.i")), get("o.i.name"), before=before, **one)
    assert not meet(to(RENAME, part("o.i")), get("o.j.name"), before=before, **one)
    # Nobody can tell a given object from one in a given one.
    assert meet(to(CHANGE, read("x")), get("*p.name"), CHANGE,
                params=(("x", OUTER), ("p", REF)))


def test_a_part_of_what_is_handed_over_may_have_another_name() -> None:
    params = ("o", O), ("q", REF)
    assert meet(put("o.i.n"), get("*q.n"), params=params)
    assert meet(put("*q.n"), get("o.j.n"), params=params)
    assert not meet(put("o.i.n"), get("*q.name"), params=params)


def test_objects_that_are_together_in_many_others() -> None:
    """Each class has two of the one before: what is shared stays small, however many there are."""
    p = program(f(result=UNIT, params=()))
    held = p.classes[0]
    classes = [*p.classes]
    for k in range(200):
        held = replace(held, id=replace(held.id, name=f"T{k}"), fields=(
            FieldDecl("a", ClassType(held.id)), FieldDecl("b", ClassType(held.id))))
        classes.append(held)
    shared = known(replace(p, classes=tuple(classes))).shared
    given = shared.an_object(held.id)
    assert len(shared.reached(given, held.id)) == 201
    # The two fields of `T..`, and the two of `C`.
    assert shared.fields(given, held.id).bit_count() == 402


# --------------------------------------------------------- what a call does

def paths(p: Program, name: str) -> tuple[set[str], set[str]]:
    """The fields and variables that a function reads and changes, for its callers."""
    doing = known(p)
    e = doing.effects(doing.calls[function(p, name).id])

    def word(x: Path | AnyPath) -> str:
        if isinstance(x, AnyPath):
            return f"{x.owner.name}.{x.step}"
        return x.root.name if not isinstance(x.root, int) else str(x.root)
    assert all(how is Change.REPLACES for _, how in e.writes)
    return {word(x) for x in e.reads}, {word(x) for x, _ in e.writes}


def test_what_a_caller_is_told() -> None:
    p = program(f(make("a"), run(RESET, borrow("a")), run(RENAME, read("p")),
                  Return(get("@gd.n")), params=(("p", REF),), a=C))
    assert paths(p, "f") == ({"D.n", "gd"}, {"C.name"})
    # Nobody else has the object that a constructor fills.
    assert paths(p, "__init__") == (set(), set())
    assert paths(p, "chain") == (set(), {"C.n"})


def test_a_function_that_calls_itself_with_the_modules_object() -> None:
    """What it does to its parameter it does to that object in the end."""
    again = func("again", ("p", REF), ("d", OTHER))
    again = replace(again, body=(put("*p.n"), run(again, Read(GC), read("d"))))
    before = make("a"), make("d", new_d())
    assert meet(to(again, borrow("a"), borrow("d")), get("@gc.n"), again, before=before, a=C, d=D)
    assert not meet(to(again, borrow("a"), borrow("d")), get("@gc.name"), again, before=before,
                    a=C, d=D)
    assert not meet(to(again, borrow("a"), borrow("d")), get("d.n"), again, before=before,
                    a=C, d=D)


def test_functions_that_call_each_other_hand_on_what_they_do() -> None:
    first, second = (func(n, ("p", REF)) for n in ("first", "second"))
    first = replace(first, body=(put("*p.n"), run(second, read("p"))))
    second = replace(second, body=(make("a"), run(first, borrow("a")), run(first, Read(GC))),
                     locals=f(a=C).locals)
    assert paths(program(first, second), "second") == ({"gc"}, {"C.n"})
    assert meet(to(second, borrow("a")), get("@gc.n"), first, second, before=(make("a"),), a=C)


def test_a_native_function_with_an_object_is_refused() -> None:
    n = replace(native("n", effects()), params=(replace(LOOKS.params[0], name="n"),))
    p = program(n)
    assert Doing(p, index_of(p)).refused == {n.id: "which takes or gives an object"}
    assert SAY.id in Doing(p, index_of(p)).calls


def test_a_class_without_fields() -> None:
    """Two objects of it are two, though nothing in them can be read."""
    p = program(f(make("a"), result=UNIT, params=(), a=C))
    c = p.classes[0]
    p = replace(p, classes=(replace(c, id=replace(c.id, name="E"), fields=()), *p.classes))
    shared = known(p).shared
    first = [shared.an_object(x.id) for x in p.classes]
    assert first == sorted(set(first)) and shared.fields(first[0], p.classes[0].id) == 0


def test_what_is_known_of_a_value_is_told_by_its_number() -> None:
    """An answer outlives the value it was asked for, and another one may get its memory."""
    p = program(f(Store(Local("q"), borrow("a")), Store(Local("r"), borrow("b")), result=UNIT,
                  params=(("a", C), ("b", C)), q=REF, r=REF))
    here = known(p).refers(p.functions[-1])
    q, r = Local("q"), Local("r")
    for k in range(100, 200, 2):
        # Nothing else is made in between, so the second has the memory of the first.
        assert here.of(Read(q, number=k)) == here.names["q"]
        assert here.of(Read(r, number=k + 1)) == here.names["r"]
    assert here.names["q"] != here.names["r"]


def test_functions_that_call_each_other_do_it_to_what_each_is_given() -> None:
    # `one(p)` and `other(d)` call each other, each with a new object.
    other = func("other", ("d", OTHER), result=UNIT)
    one = func("one", ("p", REF), result=UNIT, body=(
        put("*p.n"), make("d", new_d()), run(other, borrow("d"))))
    other = replace(other, body=(put("*d.n"), make("p", new()), run(one, borrow("p"))),
                    locals=f(p=C).locals)
    one = replace(one, locals=f(d=D).locals)
    p = program(one, other)
    found = {id.name: s.effects.writes for id, s in summarize(p).items()}
    assert found["one"] == {(AnyPath(C.id, "n"), Change.REPLACES)}
    assert found["other"] == {(AnyPath(D.id, "n"), Change.REPLACES)}


def test_a_constructor_among_functions_that_call_each_other() -> None:
    """Nobody gives it `self`, but an object that it is given beside that is the caller's."""
    grow = func("grow", ("p", REF), result=UNIT, body=(put("*p.n"), make("a")))
    grow = replace(grow, locals=f(a=C).locals)
    alone = replace(C_INIT, body=(*C_INIT.statements, run(grow, read("self"))))
    changes = frozenset({(AnyPath(C.id, "n"), Change.REPLACES)})
    found = summarize(program(alone, grow))
    assert found[grow.id].effects.writes == changes
    assert found[C_INIT.id].effects.writes == frozenset()
    # Now `__init__` takes another object of the class, too, and changes only that one.
    more = replace(C_INIT, params=(*C_INIT.params, ParamDecl("other", REF)),
                   body=(*C_INIT.statements, run(grow, read("other"))))
    grow = replace(grow, body=(put("*p.n"), make("a", call(
        C_INIT.id, num(1), text("x"), read("p"), new=True))))
    found = summarize(program(more, grow))
    assert found[grow.id].effects.writes == found[C_INIT.id].effects.writes == changes


def test_nothing_of_what_a_call_touches_is_dropped() -> None:
    p = program(f(run(LOOKS, read("x")), result=UNIT, params=(("x", REF),)))
    doing, fn = known(p), p.functions[-1]
    here, shared = doing.refers(fn), doing.shared
    asked = next(n for n in walk(fn.statements) if isinstance(n, Call))
    passed = here.passed(asked)
    assert here.by_caller(shared.fields(shared.an_object(C.id), C.id), passed, LOOKS.id)
    with pytest.raises(ValueError, match="nothing passed to looks has what it touches"):
        here.by_caller(shared.fields(shared.an_object(D.id), D.id), passed, LOOKS.id)


class Counted(int):
    """Counts the steps on the whole number."""
    steps = 0


def _counted(name: str) -> Callable[..., Any]:
    def step(self: Counted, *more: Any) -> Any:
        Counted.steps += 1
        got = getattr(int, name)(self, *more)
        return Counted(got) if type(got) is int else got
    return step


for _name in ("and", "rand", "or", "xor", "sub", "add", "neg", "invert", "rshift", "lshift",
              "divmod", "floordiv", "mod", "format", "str", "bool"):
    if hasattr(int, f"__{_name}__"):
        setattr(Counted, f"__{_name}__", _counted(f"__{_name}__"))
for _name in ("bit_length", "bit_count", "to_bytes"):
    setattr(Counted, _name, _counted(_name))


def test_the_bits_that_are_set_take_few_steps_on_the_whole_number() -> None:
    assert [set_bits(b) for b in (0, 1, 0b1010, 1 << 70)] == [[], [0], [1, 3], [70]]
    # A step costs as much as the number is wide, so one for each bit would be too many.
    assert set_bits(Counted((1 << 500) - 1)) == list(range(500))
    assert 0 < Counted.steps < 5
