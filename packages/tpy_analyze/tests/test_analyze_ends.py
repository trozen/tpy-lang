"""What the analysis makes of a `__del__`: it runs where an object ends, so what it reads and
changes belongs to the program there. An end counts where an object is made or replaced."""

from __future__ import annotations

from dataclasses import replace

import pytest

from analyze_samples import FAILS, G, f, less, of, two
from object_samples import (
    C, C_INIT, O, O_INIT, REF, at, get, lend, make, method, move, new, new_o, program, put, run, to,
)
from test_analyze_objects import MORE, SHOW
from thir_samples import BOOL, I32, STR, UNIT, borrow, func, num, read, text
from tpy_analyze import analyze
from tpy_analyze.does import Doing
from tpy_analyze.summaries import summaries
from tpy_mir import Keep, MirResult, Storage
from tpy_thir import (
    ClassType, ExprStmt, Field, FunctionDecl, If, Literal, Local, LocalDecl, Pointee, Read,
    Return, Stmt, Store, Type, While, index_of, walk,
)

TRUE, SOME = Literal(True, BOOL), less(read("k"), num(3))


def end(*body: Stmt, of: ClassType = C) -> FunctionDecl:
    return method("__del__", of=of, body=body)


# One that changes a text of the module, one that changes a number of it, one that looks at the
# text of its own object, and one of whose work nothing can be noticed.
CHANGES = end(Store(at("@gc.name"), text("ended")))
COUNTS = end(Store(G, num(9)))
LOOKS = end(ExprStmt(to(SHOW, get("*self.name"))))
SILENT = end(put("*self.n", 9))
# They make an object that ends in them, take one that is handed over, and give a new one.
MAKES = replace(f(make("c"), result=UNIT, params=(), c=C), id=func("makes").id)
DROPS = func("drops", ("c", C))
GIVES = func("gives", result=C, body=(Return(new()),))

TYPES: dict[str, Type] = {"o": O, "c": C, "h": C, "s": STR, "t": STR}


def analyzed(*body: Stmt, more: tuple[FunctionDecl, ...] = ()) -> tuple[FunctionDecl, MirResult]:
    """`p`: given, `w`: handed over, `k`: a number."""
    names = {n.name for n in walk(body) if isinstance(n, Local)}
    fn = f(*body, result=UNIT, params=(("p", REF), ("w", C), ("k", I32)),
           **{n: t for n, t in TYPES.items() if n in names})
    p = program(*MORE, MAKES, DROPS, GIVES, *more, fn)
    return p.functions[-1], analyze(p).results[fn.id]


@pytest.mark.parametrize("between", [
    (make("c"),),
    (ExprStmt(lend("h")),),
    (ExprStmt(to(GIVES)),),
    (run(DROPS, move("w")), run(MAKES)),
    # A new one in the place of another, which was there before the view.
    (Store(at("o.i"), move("w")),),
    (While(SOME, (make("c"),)),),
], ids=["a local", "a temporary", "what a call gives", "in a callee", "replaced", "each round"])
def test_a_view_does_not_look_at_what_an_end_changes(between: tuple[Stmt, ...]) -> None:
    for end_, due in ((CHANGES, Storage.OWN), (SILENT, Storage.VIEW)):
        _, r = analyzed(make("o", new_o()), Store(Local("s"), get("@gc.name")), *between,
                        ExprStmt(to(SHOW, read("s"))), more=(end_,))
        assert r.storage["s"] is due


def test_an_end_changes_what_the_object_around_it_reaches() -> None:
    """The `__del__` is that of an object inside the new one, and calls a function."""
    sets = func("sets", ("c", REF), body=(Store(at("@gc.name"), text("ended")),))
    _, r = analyzed(Store(Local("s"), get("@gc.name")), make("o", new_o()),
                    ExprStmt(to(SHOW, read("s"))), more=(sets, end(run(sets, read("self")))))
    assert r.storage["s"] is Storage.OWN


@pytest.mark.parametrize("end_, first", [(COUNTS, 2), (SILENT, 0)])
def test_an_operand_that_an_end_changes_is_saved(end_: FunctionDecl, first: int) -> None:
    # The end of the new object may come before or after `G` is read: both run in their turn.
    _, r = analyzed(ExprStmt(two(Read(G), two(Read(Field(Pointee(lend("h")), "n")), Read(G)))),
                    more=(end_,))
    assert sum(len(s.operands) for s in r.saves.values()) == first


TURNS = method("turns", result=I32, body=(put("*self.n", 9), Return(num(1))))


@pytest.mark.parametrize("body, saved", [
    ((ExprStmt(two(to(TURNS, borrow("c")), of(FAILS))),), 1),
    ((ExprStmt(two(of(FAILS), to(TURNS, borrow("c")))),), 1),
    # Of an object that was handed over, too.
    ((ExprStmt(two(to(TURNS, borrow("w")), of(FAILS))),), 1),
    # Nothing fails, or nothing is written.
    ((ExprStmt(two(to(TURNS, borrow("c")), num(1))),), 0),
    ((ExprStmt(two(get("c.n"), of(FAILS))),), 0),
])
def test_what_an_end_reads_is_written_before_or_after_an_error(
        body: tuple[Stmt, ...], saved: int) -> None:
    """Where the second operand fails, the `__del__` shows whether the first one has run."""
    for end_, due in ((end(Store(G, get("*self.n"))), saved), (LOOKS, 0), (SILENT, 0), (None, 0)):
        more = () if end_ is None else (end_,)
        _, r = analyzed(make("c"), *body, more=(TURNS, *more))
        assert sum(len(s.operands) for s in r.saves.values()) == due


def moved(r: MirResult, fn: FunctionDecl) -> list[bool]:
    """The answers about fields, in the order these stand in."""
    fields = {n.number for n in walk(fn.statements)
              if isinstance(n, Read) and isinstance(n.place, Field)}
    return [yes for n, yes in sorted(r.moves.items()) if n in fields]


KEEPS = Store(at("*p.name"), get("c.name"))
RENEWED = Store(at("c.name"), text("new"))


@pytest.mark.parametrize("body, yes", [
    ((make("c"), KEEPS), False),
    # It ends in a function that is never left.
    ((If(SOME, (make("c"), KEEPS)), While(TRUE, (Store(Local("k"), num(1)),))), False),
    # It has another text before its end for certain, or only where nothing fails before that.
    ((make("c"), KEEPS, RENEWED), True),
    ((make("c"), KEEPS, Store(Local("k"), of(FAILS)), RENEWED), False),
    # The old object ends where it is replaced, before its place has another text.
    ((make("o", new_o()), Store(at("*p.name"), get("o.i.name")), Store(at("o.i"), move("w")),
      Store(at("o.i.name"), text("new"))), False),
    # In an object without a name, and in one that is a part of another.
    ((Store(at("*p.name"), Read(Field(Pointee(lend("h")), "name"))),), False),
    ((make("o", new_o()), Store(at("*p.name"), get("o.i.name"))), False),
])
def test_what_an_end_reads_is_not_handed_over(body: tuple[Stmt, ...], yes: bool) -> None:
    for end_, due in ((LOOKS, yes), (SILENT, True)):
        fn, r = analyzed(*body, more=(end_,))
        assert moved(r, fn) == [due]


def test_a_constructor_does_not_end_the_object_that_it_makes() -> None:
    """Its end runs later, or never where the constructor fails: `self.name` is moved where it gets
    another text, and kept where the finished object has it. The objects in its fields are the next
    test."""
    keeps = Store(at("@gc.name"), get("*self.name"))
    renewed = Store(at("*self.name"), text("new"))
    for body, yes in (((keeps, renewed), True), ((keeps,), False),
                      # What is between them may fail.
                      ((keeps, put("*self.n", of(FAILS)), renewed), True)):
        init = replace(C_INIT, body=(*C_INIT.statements, *body))
        made = program(*MORE, init, LOOKS)
        fn = next(x for x in made.functions if x.id == init.id)
        r = analyze(made).results[fn.id]
        assert moved(r, fn) == [yes]


def test_an_object_in_a_field_ends_where_the_constructor_fails() -> None:
    """A text of it is moved only where nothing can fail before it gets another one."""
    keeps = Store(at("@gc.name"), get("*self.i.name"))
    renewed = Store(at("*self.i.name"), text("new"))
    for end_, due in ((LOOKS, False), (SILENT, True)):
        for between, yes in (((), True), ((Store(G, of(FAILS)),), due)):
            init = replace(O_INIT, body=(*O_INIT.statements, keeps, *between, renewed))
            made = program(*MORE, init, end_)
            fn = next(x for x in made.functions if x.id == init.id)
            assert moved(analyze(made).results[fn.id], fn) == [yes]


def test_the_end_of_the_object_around_it_reads_an_inner_text() -> None:
    outer = end(ExprStmt(to(SHOW, get("*self.i.name"))), of=O)
    made = Field(Field(Pointee(lend("x", new_o())), "i"), "name")
    for body in ((make("o", new_o()), Store(at("*p.name"), get("o.i.name"))),
                 (Store(at("*p.name"), Read(made)),)):
        for more, due in (((outer,), False), ((), True)):
            names = {n.name for n in walk(body) if isinstance(n, Local)}
            fn = f(*body, result=UNIT, params=(("p", REF),),
                   **{n: O for n in ("o", "x") if n in names})
            p = program(*MORE, *more, fn)
            assert moved(analyze(p).results[fn.id], p.functions[-1]) == [due]


@pytest.mark.parametrize("end_, keep", [(LOOKS, Keep.OWN), (COUNTS, Keep.TAKEN)])
def test_a_saved_text_is_taken_only_where_no_end_reads_it(end_: FunctionDecl, keep: Keep) -> None:
    pair = func("texts", ("a", STR), ("n", I32), result=I32, body=(Return(read("n")),))
    fn, r = analyzed(ExprStmt(to(pair, Read(Field(Pointee(lend("h")), "name")), of(FAILS))),
                     more=(pair, end_))
    kept = {n: k for s in r.saves.values() for n, k in s.operands}
    asked = next(n.number for n in walk(fn.statements)
                 if isinstance(n, Read) and isinstance(n.place, Field))
    assert kept[asked] is keep


def test_no_error_leaves_an_end() -> None:
    """It stops the program, so a caller never sees one, but may not run something before it."""
    fails = end(ExprStmt(of(FAILS)))
    p = program(*MORE, MAKES, fails)
    index = index_of(p)
    doing = Doing(p, index)
    summaries(index.written, doing)
    does = doing.calls[MAKES.id]
    assert doing.calls[fails.id].fails and not doing.calls[fails.id].output
    assert not does.fails and does.output


def test_an_end_that_makes_such_an_object_again() -> None:
    """The `__del__` and what it calls run each other."""
    again = func("again", ("k", I32), body=(If(SOME, (ExprStmt(lend("h")),)),))
    again = replace(again, locals=(LocalDecl("h", C),))
    fn = end(ExprStmt(to(again, get("*self.n"))), Store(at("@gc.name"), text("ended")))
    _, r = analyzed(Store(Local("s"), get("@gc.name")), run(again, num(1)),
                    ExprStmt(to(SHOW, read("s"))), more=(again, fn))
    assert r.storage["s"] is Storage.OWN
