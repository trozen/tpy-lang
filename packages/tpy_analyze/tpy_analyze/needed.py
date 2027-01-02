"""What somebody still needs after a step of a function: which of its variables, and which fields of
the objects that it holds itself, may be read before they get another value.

It is worked out backwards over the blocks. A step of a block has the number of the THIR node that
it runs, so what it reads is what `Doing` says of that node: a field is read by any name of its
object, and by a function that is called with it. What reads a variable that only looks at another
one reads that one, too, so a value is needed as long as something still reads one that looks at it.

A store ends the need for what it surely gives another value: a variable, all fields of an object
that is made or put into a field, and a field where the place is one object, not one of two. An
object that the function holds may be one that others have, too: a parameter `Own[..]`, or one that
a variable of a module refers to. The reads of its fields count, but a store ends no need for them,
and they are never moved: `own` gives 0. What the function is only lent has no bit here."""

from __future__ import annotations

from collections.abc import Mapping, Sequence, Set
from heapq import heappop, heappush

from tpy_mir import (
    BasicBlock, Branch, Counter, End, Fail, Goto, Invoke, MirBody, MirResult, Statement, Storage,
)
from tpy_mir import Return as Leave
from tpy_thir import (
    Borrow, ClassType, Field, ForEach, FunctionDecl, Local, Move, Node, Place, Read, Store,
    target_of, walk,
)

from .blocks import leads_to
from .does import Doing
from .refers import is_new


class Needed:
    """Answers that for one function, whose `storage` and `counter` are there.

      `given`: the stores to each variable.
      `looked_at`: for the bit of each variable that only looks at others all that it reads, further
          ones that look at something among it. What it is given anywhere counts everywhere.
      `looking`: all these variables.
      `stays`: what is still there after the function: the fields of the object that a constructor
          makes.
      `ending`: what runs at the ends of the function's own objects reads of them; of the one that
          a constructor makes only what the objects inside it run.

    All sets are bits as in `Refers`, but for those that hold only what is the function's own:
    these start at the first bit behind the shared ones."""

    def __init__(self, doing: Doing, fn: FunctionDecl, body: MirBody,
                 given: Mapping[str, Sequence[Store]], result: MirResult) -> None:
        self.doing, self.fn, self.body, self.result = doing, fn, body, result
        self.here = doing.refers(fn)
        self.shared = len(doing.shared.paths)
        views = {bit: given.get(name, ()) for name, bit in self.here.variables.items()
                 if name in result.storage and result.storage[name] is Storage.VIEW}
        self.looked_at = dict.fromkeys(views, 0)
        self.looking = sum(views)
        again = True
        while again:
            again = False
            for bit, stores in views.items():
                found = self.looked_at[bit]
                for s in stores:
                    found |= self.followed(doing.of_node(s.value, self.here).reads)
                if found != self.looked_at[bit]:
                    self.looked_at[bit], again = found, True
        self.stays = 0
        for p in fn.params:
            made = target_of(p.type)
            if is_new(fn, p.name) and isinstance(made, ClassType):
                self.stays = doing.shared.fields(self.here.objects[p.name],
                                                 made.id) >> self.shared
        # An object ends somewhere in a block, or where an error leaves it. After that no store
        # gives its fields another value, so what its end reads is needed at the end of each
        # block: of those where the function is left alone it would be missed for an object of
        # an inner list, and in a function that is never left.
        self.ending = doing.read_at_ends(self.here) >> self.shared

    def followed(self, reads: int) -> int:
        """All that is read where these variables and fields are: what those of them look at is,
        too."""
        views = reads & self.looking
        while views:
            one = views & -views
            reads |= self.looked_at[one]
            views ^= one
        return reads

    def reads(self, n: Node) -> int:
        """What a node itself reads of the function's own."""
        return self.followed(self.doing.of_node(n, self.here).reads) >> self.shared

    def holds(self, p: Place) -> int:
        """What a place holds of the function's own, others may have the rest."""
        return self.here.held(p) >> self.shared

    def own(self, p: Place) -> int:
        """What a place holds, if nobody else may have it, else 0."""
        bits = self.here.held(p)
        return 0 if self.here.may_be(bits) & self.doing.shared.all else bits >> self.shared

    def renews(self, p: Place) -> int:
        """What surely has another value after a store to this place."""
        if isinstance(p, Field) and self.here.at(p.place).bit_count() > 1:
            return 0
        return self.own(p)

    def after(self, asked: Set[int]) -> dict[int, int]:
        """What is needed once each of these nodes has run, by its number. One that no way leads to
        is not there."""
        blocks, does = self.body.blocks, _Steps(self)
        steps = [[does.of(s) for s in _backwards(b)] for b in blocks]
        # Of each block what it reads first, and what it stores to.
        last = [self.ending | (self.stays if isinstance(b.end, Leave) else 0) for b in blocks]
        reads = list(last)
        stores = [0] * len(blocks)
        for k in range(len(blocks)):
            for read, written in steps[k]:
                stores[k] |= written
                reads[k] = reads[k] & ~written | read
        live = _spread(reads, stores, [leads_to(b.end) for b in blocks])
        found: dict[int, int] = {}
        for k, b in enumerate(blocks):
            if isinstance(b.end, Invoke) and b.end.what.number in asked:
                found[b.end.what.number] = live[b.end.ok]
            if any(s.number in asked for s in b.statements):
                now = last[k]
                for end in leads_to(b.end):
                    now |= live[end]
                for s, (read, written) in zip(_backwards(b), steps[k]):
                    if s.number is not None and s.number in asked:
                        found[s.number] = now
                    now = now & ~written | read
        return found


def _backwards(b: BasicBlock) -> list[Statement | End]:
    return [b.end, *reversed(b.statements)]


def _spread(reads: list[int], stores: list[int], then: list[tuple[int, ...]]) -> list[int]:
    """What is needed at the start of each block. `then`: those that may run next. Of the blocks
    that wait the first in `_last_first` is next, so each is done once at most if there is no
    loop."""
    order = _last_first(then)
    at = {k: n for n, k in enumerate(order)}
    before: list[list[int]] = [[] for _ in then]
    for k, ends in enumerate(then):
        for end in ends:
            before[end].append(k)
    live = list(reads)
    waits = [bool(found) for found in live]
    todo = [n for n, k in enumerate(order) if waits[k]]
    while todo:
        k = order[heappop(todo)]
        waits[k] = False
        for j in before[k]:
            more = live[k] & ~stores[j] & ~live[j]
            if more:
                live[j] |= more
                if not waits[j]:
                    waits[j] = True
                    heappush(todo, at[j])
    return live


def _last_first(then: list[tuple[int, ...]]) -> list[int]:
    """The blocks, each behind all that may run after it, but for the way back in a loop."""
    order, seen = [], [False] * len(then)
    todo = [*reversed(range(len(then)))]
    while todo:
        k = todo.pop()
        if k < 0:
            order.append(~k)
        elif not seen[k]:
            seen[k] = True
            todo += (~k, *then[k])
    return order


class _Steps:
    """What the steps of the blocks read and store to, of the function's own.

      `nodes`: those of the function by their number.
      `names`: the bit of each variable, 0 for one that only the blocks have. But a loop that counts
          in its variable reads and stores to that one on the way back to its head, where the blocks
          have a counter: that counter has the bit of the variable.
      `further`: the bits of those that say where something else is: it is not enough to say that
          such a variable is read. They look at a value, refer to an object or hold one.
    """

    def __init__(self, needed: Needed) -> None:
        self.needed = needed
        self.nodes: dict[int, Node] = {}
        for n in walk(needed.fn.statements):
            number = getattr(n, "number", None)
            if number is not None:
                self.nodes[number] = n
        self.names = {v.name: 0 for v in needed.body.locals}
        self.names |= {name: bit >> needed.shared for name, bit in needed.here.variables.items()}
        here = needed.here
        self.further = needed.looking >> needed.shared
        for name, bit in here.variables.items():
            if name in here.names or name in here.objects:
                self.further |= bit >> needed.shared
        for b in needed.body.blocks:
            for s in b.statements:
                loop = self.nodes[s.number] if s.number is not None else None
                if (isinstance(loop, ForEach) and isinstance(s, Store) and s.place == loop.local
                        and isinstance(s.value, Read) and isinstance(s.value.place, Local)
                        and needed.result.counter[s.number] is Counter.SAME):
                    self.names[s.value.place.name] = self.names[loop.local.name]

    def of(self, s: Statement | End) -> tuple[int, int]:
        """What a step reads, and what it surely gives another value after that."""
        if isinstance(s, Store):
            number, v, into = s.number, s.value, s.place
        elif isinstance(s, Invoke):
            number, v, into = s.what.number, s.what, s.into
        elif isinstance(s, Branch):
            number, v, into = s.number, s.cond, None
        elif isinstance(s, Leave):
            number, v, into = s.number, s.value, None
        elif isinstance(s, (Goto, Fail)):
            return 0, 0
        else:
            raise TypeError(f"no rule for what this reads: {s!r}")
        n = self.nodes[number] if number is not None else None
        if n is not None and not isinstance(n, ForEach):
            return self.needed.reads(n), self.needed.renews(n.place) if isinstance(n, Store) else 0
        # A step that no node stands for, as those of a loop over numbers: it reads only variables
        # that have a plain value of their own.
        read = 0
        for r in walk(v) if v is not None else ():
            if isinstance(r, (Read, Move, Borrow)):
                bit = self.bit(r.place)
                if not isinstance(r, Read) or bit & self.further:
                    raise TypeError(f"no rule for what this reads: {r!r}")
                read |= bit
        return read, self.bit(into) if into is not None else 0

    def bit(self, p: Place) -> int:
        if not isinstance(p, Local):
            raise TypeError(f"no rule for what this reads: {p!r}")
        return self.names[p.name]
