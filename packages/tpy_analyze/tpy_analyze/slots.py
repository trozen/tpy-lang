"""Where each variable lives: in the innermost list of statements around
everything that names it. No number is carried from one round of a loop to the next
by a variable that only the loop names: sema refuses to read it there.

A loop over numbers can count in its own variable where that lives in its body and nothing
else stores to it."""

from __future__ import annotations

import sys
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import NamedTuple

from tpy_mir import BodyId, BodyPart, MirResult, Slot
from tpy_mir import Counter as Counts
from tpy_thir import (
    Block, Break, Call, Continue, Convert, Count, ExprStmt, ForEach, FunctionDecl, If,
    Literal, Local, Logic, Op, Place, Read, Return, Stmt, Store, Value, While, operands,
)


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


def slots(fn: FunctionDecl, result: MirResult) -> Variables:
    """Fills `slots` and `counter` of one function."""
    found = _Slots()
    found.body(fn.statements, BodyId())
    names = {v.name for v in fn.locals}
    count: Counter[BodyId] = Counter()
    for name, (body, at, starts) in found.lives.items():
        if name in names:
            result.slots.put(name, Slot(body, count[body], at, starts))
            count[body] += 1
    for loop, name in found.loops.items():
        own = (name in names and found.lives[name].body == BodyId(loop)
               and found.all.stores[name] == 1)
        result.counter.put(loop, Counts.SAME if own else Counts.SEPARATE)
    return found.all


class _Lives(NamedTuple):
    """Where a variable lives by what has named it so far; the fields are those of `Slot`."""
    body: BodyId
    at: int
    starts: bool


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
    """

    def __init__(self) -> None:
        self.lives: dict[str, _Lives] = {}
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

    def body(self, statements: Iterable[Stmt], id: BodyId, value: Value | None = None,
             each: Local | None = None) -> None:
        """`value`: what stands after the statements of a block. `each`: the variable of a
        loop, which every round stores first."""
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
        self.here, self.now = outer
        if id != self.here:
            self.around[id] = outer

    def statement(self, s: Stmt) -> None:
        self.numbers(s.number, s.number)
        if isinstance(s, If):
            self.value(s.cond)
            self.body(s.then, BodyId(s.number, BodyPart.THEN))
            self.body(s.orelse, BodyId(s.number, BodyPart.ELSE))
        elif isinstance(s, While):
            self.value(s.cond)
            self.body(s.body, BodyId(s.number))
        elif isinstance(s, ForEach) and isinstance(s.source, Count):
            assert s.number is not None
            for v in (s.source.start, s.source.stop, s.source.step):
                self.value(v)
            self.loops[s.number] = s.local.name
            self.body(s.body, BodyId(s.number), each=s.local)
        elif isinstance(s, (Break, Continue)):
            pass
        elif isinstance(s, (Store, ExprStmt, Return)):
            if s.value is not None:
                self.value(s.value)
            if isinstance(s, Store):
                self.place(s.place, stored=True)
                if isinstance(s.place, Local):
                    self.all.given.setdefault(s.place.name, []).append(s)
        else:
            raise TypeError(f"no rule for the variables of {s!r}")

    def value(self, v: Value) -> None:
        self.numbers(v.number, v.number)
        if isinstance(v, Read):
            self.place(v.place)
        elif isinstance(v, (Op, Convert, Call)):
            for a in operands(v):
                self.value(a)
        elif isinstance(v, Logic):
            self.value(v.a)
            self.value(v.b)
        elif isinstance(v, Block):
            self.body(v.body, BodyId(v.number), v.value)
        elif not isinstance(v, Literal):
            raise TypeError(f"no rule for the variables of {v!r}")

    def place(self, p: Place, stored: bool = False) -> None:
        if isinstance(p, Local):
            self.all.stores[p.name] += stored
            before = self.lives.get(p.name)
            self.lives[p.name] = (_Lives(self.here, self.now, stored) if before is None
                                  else self.still_open(before))
