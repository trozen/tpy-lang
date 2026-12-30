"""Where each variable lives: in the innermost list of statements around
everything that names it. No number is carried from one round of a loop to the next
by a variable that only the loop names: sema refuses to read it there.

An object lives where all that names it can see it: its own variable, and each reference that may
refer to it. A variable of a module is such a reference while only the code of its module names it.
Is that the statement that makes the object, it is made in place. Is it the list that this statement
is in, it is declared there. Further out it is an `optional`, empty until the object is made, which
may be on one way through the function only. Where a function or another module names the
variable of the module that refers to it, nothing here says when it is needed last: it is `static`
and lives as long as the program. Out of a loop it does not come yet: the next round
would need the place while something may still refer to the object that is there.

A loop over numbers can count in its own variable where that lives in its body and nothing
else stores to it."""

from __future__ import annotations

import sys
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from typing import NamedTuple

from tpy_mir import BodyId, BodyPart, Gathered, MirResult, Slot
from tpy_mir import Counter as Counts
from tpy_thir import (
    Block, Borrow, Break, Call, ClassType, Continue, Convert, Copy, Count, ExprStmt, Field, ForEach,
    FunctionDecl, Global, If, Literal, Local, LocalKind, Logic, Move, Op, Place, Read, Return, Stmt,
    Store, Typing, Value, While, new_object, operands, values_in,
)

from .does import Doing
from .errors import NotAnalyzed
from .refers import variable


@dataclass
class Variables:
    """What `storage` and `moves` need to know of the variables of a function, its parameters
    included.

      `stores`: how many places store to each, a loop to its own variable among them.
      `given`: the stores to each but those of loops.
      `within`: the numbers of all that is in a list of statements, those of the lists inside it
          and of the value after the statements of a block among them.
    """
    stores: Counter[str] = field(default_factory=Counter)
    given: dict[str, list[Store]] = field(default_factory=dict)
    within: dict[BodyId, range] = field(default_factory=dict)

    def all_given(self, name: str) -> list[Store] | None:
        """The stores to a variable; None: a loop stores to it, too."""
        found = self.given.get(name, [])
        return found if len(found) == self.stores[name] else None


def slots(doing: Doing, fn: FunctionDecl, gaps: Gathered, result: MirResult) -> Variables:
    """Fills `slots` and `counter` of one function. `gaps` has then what cannot be placed."""
    found = _Slots(doing.refers(fn).typing)
    found.body(fn.statements, BodyId())
    names = {v.name for v in fn.locals}
    lives = {name: Slot(body, 0, at, starts) for name, (body, at, starts) in found.lives.items()
             if name in names and isinstance(name, str)}
    lives |= _objects(doing, fn, found, gaps)
    count: Counter[BodyId] = Counter()
    # What is declared first is the first; of one statement in the order they are named.
    for name, slot in sorted(lives.items(), key=lambda e: e[1].at):
        result.slots.put(name, replace(slot, position=count[slot.body]))
        count[slot.body] += 1
    for loop, name in found.loops.items():
        own = (name in names and found.lives[name].body == BodyId(loop)
               and found.all.stores[name] == 1)
        result.counter.put(loop, Counts.SAME if own else Counts.SEPARATE)
    return found.all


def _objects(doing: Doing, fn: FunctionDecl, found: _Slots, gaps: Gathered) -> dict[str, Slot]:
    """Where the objects live that the function makes."""
    here = doing.refers(fn)
    # The names that may refer to the same objects count as one, whatever they are.
    names: dict[int, _Lives] = {}
    each: dict[str | Global, _Lives] = {}
    for q, objects in here.names.items():
        if q in found.lives:
            # Of a variable that somebody else can read later there is no end.
            life = each[q] = (_FOR_GOOD if isinstance(q, Global) and doing.named[q] != {fn.id}
                              else found.lives[q])
            names[objects] = found.around_both(names.get(objects, life), life)
    lives = {name: found.lives[name] for name in found.made}
    for objects, life in names.items():
        for name in here.held_by(objects):
            if name in lives:
                lives[name] = found.around_both(lives[name], life)
    out = {}
    for name, made in found.made.items():
        life, lasting = lives[name], lives[name].at == _FOR_GOOD.at
        if life.body == made.inside:
            out[name] = Slot(life.body, 0, life.at, starts=True)
            continue
        loop = found.loop[made.body]
        if loop is not None and not found.is_in(life.body, loop):
            with gaps.within(fn, made.store):
                # Nothing gets out of a loop but by a variable that the source names.
                hidden = {v.name for v in fn.locals if v.kind is not LocalKind.NAMED}
                keeps = next(q for q, life in [(name, found.lives[name]), *each.items()]
                             if q not in hidden and not found.is_in(life.body, loop) and (
                                 q == name or name in here.held_by(here.names[q])))
                called = keeps if isinstance(keeps, str) else keeps.name
                raise NotAnalyzed(f"a new object for {called}, which lives longer than the loop,")
        if lasting:
            out[name] = Slot(made.body, 0, made.at, starts=True, static=True)
        elif life.body == made.body and (made.inside is not None or found.lives[name].starts):
            out[name] = Slot(made.body, 0, made.at, starts=True)
        else:
            out[name] = Slot(life.body, 0, life.at, optional=True)
    return out


class _Made(NamedTuple):
    """Where an object is made.

      `store`: the store that gives it to its variable.
      `body`, `at`: the list of statements, and the one there that the store is or is a part of.
      `inside`: the list that a new object has where it is only lent; that is no list of the
          output, as the object is made in place.
    """
    store: Store
    body: BodyId
    at: int
    inside: BodyId | None


class _Lives(NamedTuple):
    """Where a variable lives by what has named it so far; the fields are those of `Slot`."""
    body: BodyId
    at: int
    starts: bool


# Not over with the function. No statement has this number.
_FOR_GOOD = _Lives(BodyId(), -1, False)

# The lowest and the highest number of a list with nothing in it.
_NO_NUMBERS = sys.maxsize, -1


class _Slots:
    """Goes through a body once, in the order of the source.

      `lives`: the variables in the order they are named first.
      `all`: what else is found out about them.
      `loops`: the variable of each loop over numbers.
      `here`: the list of statements that is gone through now, and `now` the one of them.
      `low`, `high`: the lowest and the highest number in `here` so far. Not the first and the
          last: operands are gone through in the order they run, but numbered in the order of
          the parameters. The numbers of one list have no gap.
      `around`: for each list that is done, the one around it and the statement there that
          it is a part of; or one further out, where `still_open` has gone that way before.
      `outside`: the same for every list, and never one further out. `depth`: how many lists are
          around each.
      `far`: for each list one around it, chosen by the depth alone so that few steps lead from
          any list to any around it: each step over one goes twice as far or back to the next.
      `loop`: for each list the innermost one, itself or around it, that runs again and again:
          one of a loop, or in the condition of one. `again`: a condition of a loop is gone
          through now.
      `made`: the variables that hold an object, with where it is made.
    """

    def __init__(self, typing: Typing) -> None:
        self.typing = typing
        self.outside: dict[BodyId, tuple[BodyId, int]] = {}
        self.depth = {BodyId(): 0}
        self.far = {BodyId(): BodyId()}
        self.loop: dict[BodyId, BodyId | None] = {BodyId(): None}
        self.again = False
        self.made: dict[str, _Made] = {}
        self.lives: dict[str | Global, _Lives] = {}
        self.all = Variables()
        self.loops: dict[int, str] = {}
        self.around: dict[BodyId, tuple[BodyId, int]] = {}
        self.here, self.now = BodyId(), 0
        self.low, self.high = _NO_NUMBERS

    def numbers(self, low: int | None, high: int | None) -> None:
        """Takes these and what is between them into the list that is gone through."""
        assert low is not None and high is not None
        self.low, self.high = min(self.low, low), max(self.high, high)

    def still_open(self, before: _Lives) -> _Lives:
        """The same in the innermost list around it that is not done."""
        body, at, passed = before.body, before.at, []
        while body in self.around:
            passed.append(body)
            body, at = self.around[body]
        # Nobody has to go this way again.
        self.around.update(dict.fromkeys(passed, (body, at)))
        return _Lives(body, at, False) if passed else before

    def enter(self, id: BodyId, repeated: bool) -> None:
        """Takes in a list that is in the one that is gone through."""
        around = self.here
        self.outside[id] = around, self.now
        self.depth[id] = self.depth[around] + 1
        self.loop[id] = id if repeated else self.loop[around]
        far = self.far[around]
        farther = self.far[far]
        even = self.depth[around] - self.depth[far] == self.depth[far] - self.depth[farther]
        self.far[id] = farther if even else around

    def out_to(self, body: BodyId, depth: int) -> BodyId:
        """The list that is this deep, itself or around it."""
        while self.depth[body] > depth:
            far = self.far[body]
            body = far if self.depth[far] >= depth else self.outside[body][0]
        return body

    def is_in(self, body: BodyId, outer: BodyId) -> bool:
        return self.out_to(body, self.depth[outer]) == outer

    def around_both(self, a: _Lives, b: _Lives) -> _Lives:
        """The innermost list that both are in, and the first statement there with one of them."""
        depth = min(self.depth[a.body], self.depth[b.body])
        x, y = self.out_to(a.body, depth), self.out_to(b.body, depth)
        while x != y:
            # Two lists of one depth have their far ones at one depth, too.
            apart = self.far[x] != self.far[y]
            x, y = ((self.far[x], self.far[y]) if apart else
                    (self.outside[x][0], self.outside[y][0]))
        return _Lives(x, min(self.statement_in(x, a), self.statement_in(x, b)), False)

    def statement_in(self, body: BodyId, life: _Lives) -> int:
        """The statement of this list with where something lives, which is in the list."""
        if life.body == body:
            return life.at
        return self.outside[self.out_to(life.body, self.depth[body] + 1)][1]

    def body(self, statements: Iterable[Stmt], id: BodyId, value: Value | None = None,
             each: Local | None = None, repeated: bool = False) -> None:
        """`value`: what stands after the statements of a block. `each`: the variable of a
        loop, which every round stores first."""
        if id != self.here:
            self.enter(id, repeated or self.again)
        again, self.again = self.again, False
        outer, self.here = (self.here, self.now), id
        before, (self.low, self.high) = (self.low, self.high), _NO_NUMBERS
        if each is not None:
            self.place(each, stored=True)
        for s in statements:
            assert s.number is not None
            self.now = s.number
            self.statement(s)
        if value is not None:
            assert value.number is not None
            self.now = value.number
            self.value(value)
        self.all.within[id] = range(self.low, self.high + 1)
        self.numbers(*before)
        (self.here, self.now), self.again = outer, again
        if id != self.here:
            self.around[id] = outer

    def statement(self, s: Stmt) -> None:
        self.numbers(s.number, s.number)
        if isinstance(s, If):
            self.value(s.cond)
            self.body(s.then, BodyId(s.number, BodyPart.THEN))
            self.body(s.orelse, BodyId(s.number, BodyPart.ELSE))
        elif isinstance(s, While):
            again, self.again = self.again, True
            self.value(s.cond)
            self.again = again
            self.body(s.body, BodyId(s.number), repeated=True)
        elif isinstance(s, ForEach) and isinstance(s.source, Count):
            assert s.number is not None
            for v in (s.source.start, s.source.stop, s.source.step):
                self.value(v)
            self.loops[s.number] = s.local.name
            self.body(s.body, BodyId(s.number), each=s.local, repeated=True)
        elif isinstance(s, (Break, Continue)):
            pass
        elif isinstance(s, (Store, ExprStmt, Return)):
            if s.value is not None:
                self.value(s.value)
            if isinstance(s, Store):
                self.place(s.place, stored=True)
                if isinstance(s.place, Local):
                    self.all.given.setdefault(s.place.name, []).append(s)
                    if isinstance(self.typing.place(s.place), ClassType):
                        self.made.setdefault(s.place.name, _Made(s, self.here, self.now, None))
        else:
            raise TypeError(f"no rule for the variables of {s!r}")

    def value(self, v: Value) -> None:
        self.numbers(v.number, v.number)
        if isinstance(v, (Read, Borrow, Move)):
            self.place(v.place)
        elif isinstance(v, (Op, Convert, Call, Copy)):
            for a in operands(v):
                self.value(a)
        elif isinstance(v, Logic):
            self.value(v.a)
            self.value(v.b)
        elif isinstance(v, Block):
            s = new_object(v)
            if s is not None and isinstance(s.place, Local):
                self.made[s.place.name] = _Made(s, self.here, self.now, BodyId(v.number))
            self.body(v.body, BodyId(v.number), v.value)
        elif not isinstance(v, Literal):
            raise TypeError(f"no rule for the variables of {v!r}")

    def place(self, p: Place, stored: bool = False) -> None:
        while isinstance(p, Field):
            # A store to a field changes the object, it does not make it.
            p, stored = p.place, False
        for v in values_in(p):
            self.value(v)
        name = variable(p)
        if name is not None:
            if isinstance(name, str):
                self.all.stores[name] += stored
            before = self.lives.get(name)
            self.lives[name] = (_Lives(self.here, self.now, stored) if before is None
                                else self.still_open(before))
