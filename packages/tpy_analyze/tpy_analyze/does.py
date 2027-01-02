"""What running a piece of a body does, and when two pieces may not change places."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace

from tpy_thir import (
    AnyPath, Block, Borrow, Break, Call, Change, Check, ClassType, Continue, Convert, Copy, Count,
    Effects, ExprStmt, Failure, Field, Float, ForEach, FuncId, FunctionDecl, Global, If, Index,
    Literal, Local, Logic, Move, Node, Op, Path, Place, Pointee, Program, Read, Ref, Return, Store,
    Type, Typing, While, known_step, target_of,
)

from .refers import Refers, Shared


@dataclass(frozen=True, slots=True)
class Does:
    """What a piece of a body does. For `G = n + 1` that is: it reads `n`, writes `G` and
    can fail with an overflow.

      `reads`, `writes`: a set of variables and fields as the bits of one number, `Shared`
          and `Refers` say which bit is whose. So two large sets are joined or compared in one
          step.
      `output`: it writes something out.
      `fails`: how it can fail. A check of the compiler's own is there by its kind: each
          kind raises another class of error.
      `known`: it does nothing else. False: it calls a function that does not say what it
          does, which may read and write whatever a variable of a module holds, print and
          fail.
    """
    reads: int = 0
    writes: int = 0
    output: bool = False
    fails: frozenset[str | Failure | Check] = frozenset()
    known: bool = True

    def __or__(self, other: Does) -> Does:
        return Does(self.reads | other.reads, self.writes | other.writes,
                    self.output or other.output, self.fails | other.fails,
                    self.known and other.known)


NOTHING = Does()
_OVERFLOW = Does(fails=frozenset({Check.OVERFLOW}))
_TOO_LARGE = Does(fails=frozenset({"int too large to convert to float"}))
_NOT_A_NUMBER = Does(fails=frozenset({"cannot convert float NaN to integer"}))
_STEP_IS_0 = Does(fails=frozenset({"range() arg 3 must not be zero"}))


class Doing:
    """Answers what any piece of one program does, and whether two may change places. It is
    the one place where what a declaration or an answer says (`Effects`) and what is worked out
    with (`Does`) are made from each other.

      `shared`: the bits that mean the same in every function.
      `calls`: what a call of each function does. Those of the library are here from the
          start, `summaries` adds the others.
      `looks`: which variables of modules a call of each function reads, known before `calls`.
      `named`: for each variable of a module the functions that name it.
      `refused`: the functions of the library for which that cannot be said yet, and why.
    """

    def __init__(self, program: Program, index: Index) -> None:
        self.index, self.shared = index, Shared(index)
        self.calls: dict[FuncId, Does] = {}
        self.looks: dict[FuncId, int] = {}
        self.named: dict[Global, set[FuncId]] = {}
        self.refused: dict[FuncId, str] = {}
        for f in program.functions:
            if f.native is not None:
                e = f.native.effects
                why = _refused(f, e)
                if why is not None:
                    self.refused[f.id] = why
                else:
                    does = Does(self._set(e.reads), self._set(p for p, _ in e.writes),
                                e.output, e.fails, e.known)
                    self.calls[f.id] = does
                    self.looks[f.id] = does.reads if e.known else self.shared.all
        self._refers: dict[FuncId, Refers] = {}
        self._at_ends: dict[Refers, int] = {}
        self._effects: dict[Does, Effects] = {}

    def _set(self, paths: Iterable[Path | AnyPath]) -> int:
        found = 0
        for p in paths:
            # What it reads of a parameter is the value that the call has given it.
            if isinstance(p, Path) and isinstance(p.root, Global):
                found |= self.shared.bits[p.root]
        return found

    def refers(self, fn: FunctionDecl) -> Refers:
        """The bits of a function. `looks` has to be there for all that it calls."""
        if fn.id not in self._refers:
            self._refers[fn.id] = Refers(self.shared, self.index, fn, self.looks)
        return self._refers[fn.id]

    def of_node(self, n: Node, here: Refers) -> Does:
        """What a node of a function does, without the parts it is made of: itself, and by the
        objects that end there."""
        does = self._of_itself(n, here)
        t, place = self.ends(n, here.typing)
        if not self.index.run_at_end(t):
            return does
        # Of a new object itself nobody reads anything after its end.
        return does | self.of_end(here.at(place) if place is not None else 0, t, here)

    def _of_itself(self, n: Node, here: Refers) -> Does:
        if isinstance(n, Read):
            return Does(reads=here.held(n.place))
        if isinstance(n, Store):
            return Does(writes=here.held(n.place))
        if isinstance(n, Move):
            # Nothing of the object is left there.
            held = here.held(n.place)
            return Does(reads=held, writes=held)
        if isinstance(n, Copy):
            return Does(reads=here.copied(n))
        if isinstance(n, ForEach) and isinstance(n.source, Count):
            return (Does(writes=here.held(n.local))
                    | (_STEP_IS_0 if known_step(n.source) is None else NOTHING))
        if isinstance(n, Op):
            return Does(fails=n.checks) if n.checks else NOTHING
        if isinstance(n, Convert):
            if not n.checked:
                return NOTHING
            if isinstance(n.type, Float):
                return _TOO_LARGE
            of_float = isinstance(here.typing.value(n.value), Float)
            return _OVERFLOW | _NOT_A_NUMBER if of_float else _OVERFLOW
        if isinstance(n, Call):
            return self.of_call(self.calls[n.target.func], n, here)
        if isinstance(n, (Literal, Local, Global, Field, Pointee, Borrow, Logic, Block, ExprStmt,
                          If, While, Return, Break, Continue)):
            return NOTHING
        raise TypeError(f"nothing says what this does: {n!r}")

    def of_call(self, does: Does, call: Call, here: Refers) -> Does:
        """What a function that does this does when it is called here."""
        if not (does.reads | does.writes) & self.shared.given:
            return does
        passed = here.passed(call)
        return replace(does, reads=here.by_caller(does.reads, passed, call.target.func),
                       writes=here.by_caller(does.writes, passed, call.target.func))

    def ends(self, n: Node, typing: Typing) -> tuple[Type | None, Place | None]:
        """The type of the object that counts as one that ends at a node, and the place that holds
        it, None for a new one. Where each object really ends is not worked out. An end counts
        where an object is made, and where another one is stored to its place. That is enough for
        whoever asks whether something stays the same from one point to a later one. An object that
        ends between the two

          - was made between them, by a call that counts;
          - or was there before in a variable of this list of statements or one around it: then it
            ends after whatever was declared later, so not between them;
          - or was there before and another one was stored to its place, which counts;
          - or was there before and was handed on. Then it is stored to a place of whoever takes
            it, which counts there and for the call, or returned, by a call that counts; or it is
            not taken, and ends with the variable of the caller.

        A node that ends an object in any other way has to be told here."""
        if isinstance(n, Call):
            return n.type, None
        if isinstance(n, Store):
            return typing.place(n.place), n.place
        return None, None

    def runs(self, n: Node, typing: Typing) -> tuple[FuncId, ...]:
        """The functions that a node runs: the one it calls, and those of the objects that end."""
        called = (n.target.func,) if isinstance(n, Call) else ()
        return *called, *self.index.run_at_end(self.ends(n, typing)[0])

    def of_end(self, objects: int, t: Type | None, here: Refers,
               only_inside: bool = False) -> Does:
        """What runs where these objects of the type end. `only_inside`: where only those inside
        them do."""
        ends = self.index.run_at_end(t)
        if only_inside and isinstance(t, ClassType):
            ends = tuple(f for f in ends if f != self.index.enders.get(t.id))
        if not ends:
            return NOTHING
        does = NOTHING
        for func in ends:
            does |= self.calls[func]
        assert isinstance(t, ClassType)
        passed = self.shared.reached(objects, t.id)
        # No error leaves a `__del__`: it stops the program, which can be seen as an output can.
        return replace(does, reads=here.by_caller(does.reads, passed, ends[0]),
                       writes=here.by_caller(does.writes, passed, ends[0]),
                       fails=frozenset(), output=does.output or bool(does.fails))

    def read_at_ends(self, here: Refers) -> int:
        """What the ends of the function's own objects read, wherever in it they are and however it
        is left. Of the object that a constructor makes only what is inside ends with it: where the
        constructor fails, no `__del__` runs for the object itself."""
        if here in self._at_ends:
            return self._at_ends[here]
        found = 0
        for name, objects in here.objects.items():
            found |= self.of_end(objects, target_of(here.typing.locals[name]), here,
                                 only_inside=name == here.made).reads
        self._at_ends[here] = found
        return found

    def of_one(self, does: Does, fn: FunctionDecl) -> Does:
        """What `fn` does of what the functions do that it calls and that call it: it is never
        given an object of a class that only the others take."""
        others = self.shared.given & ~self.shared.given_to(fn)
        if not (does.reads | does.writes) & others:
            return does
        return replace(does, reads=does.reads & ~others, writes=does.writes & ~others)

    def seen_outside(self, does: Does) -> Does:
        """The same without what only the function itself has."""
        return replace(does, reads=does.reads & self.shared.all,
                       writes=does.writes & self.shared.all)

    def conflict(self, a: Does, b: Does, here: Refers) -> bool:
        """Whether it can be noticed which of the two ran first. Of two overflows it can be,
        by the line of the error, and is no conflict: the language leaves that open."""
        # What is left behind after an error: what others have, and what the ends read then.
        left = self.shared.all | self.read_at_ends(here)
        writes, others = here.may_be(self._may_write(a)), here.may_be(self._may_write(b))
        either = a.fails | b.fails
        return bool(writes & (b.reads | b.writes) or others & (a.reads | a.writes)
                    or (a.output or not a.known) and (b.output or not b.known)
                    or a.fails and (b.output or not b.known or b.writes & left)
                    or b.fails and (a.output or not a.known or a.writes & left)
                    or a.fails and b.fails and (
                        len(either) > 1 or any(isinstance(f, Failure) for f in either)))

    def may_change(self, a: Does, b: Does, here: Refers) -> bool:
        """Whether `a` may write something that `b` reads. Of two calls that do not say what
        they do it may be something that is no variable of the program."""
        return (not a.known and not b.known
                or bool(here.may_be(self._may_write(a))
                        & (b.reads if b.known else b.reads | self.shared.all)))

    def _may_write(self, d: Does) -> int:
        return d.writes if d.known else d.writes | self.shared.all

    def effects(self, d: Does) -> Effects:
        """The same as a caller sees it, who does not see what is the function's own."""
        found = self._effects.get(d)
        if found is None:
            found = self._effects[d] = Effects(
                d.known, frozenset(self.shared.told(d.reads)),
                frozenset([(p, Change.REPLACES) for p in self.shared.told(d.writes)]),
                output=d.output, fails=told(d.fails))
        return found


def told(fails: frozenset[str | Failure | Check]) -> frozenset[str | Failure]:
    """The same in the words of the model, which has one for all checks."""
    return frozenset(Failure.CHECK if isinstance(f, Check) else f for f in fails)


def _refused(f: FunctionDecl, e: Effects) -> str | None:
    """What is declared here and has no place in a `Does`: nothing of it may be lost."""
    writes = [p for p, _ in e.writes]
    if any(not isinstance(p, Path) or p.steps for p in (*e.reads, *writes)):
        return "which reads or changes a part of an object"
    if any(isinstance(p, Path) and not isinstance(p.root, Global) for p in writes):
        return "which changes what it is given"
    if e.keeps or e.result_from:
        return "which keeps or lends an object"
    if any(how is not Change.REPLACES for _, how in e.writes):
        return "which adds or removes elements"
    if any(isinstance(t, (Ref, ClassType)) for t in (f.result, *(p.type for p in f.params))):
        return "which takes or gives an object"
    return None
