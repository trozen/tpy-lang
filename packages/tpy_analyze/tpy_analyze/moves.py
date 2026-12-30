"""Which operands a native function may take over. `t + x` may use the memory of the text `t`,
made longer, for its result: the library declares that `+` adopts its left operand. This says
where nobody can notice it. Where that is not sure, the answer is no, and the text is copied.

What another call has just made belongs to nobody else, so it may be taken over: the result of a
function with a body, or of one that adopts itself. A variable is handed over where nobody needs
its old value any more:

  - Its value cannot be modified, and it has its own.
  - Nothing reads it again before the next store to it, on any way through the function.
  - Of the same statement only the other operands read it: anything else that runs earlier may
    still look at the text when the function runs.
  - No other variable looks at it where the call runs. One that lives in a list of statements
    that the call is not in is not there yet, or gone. This is not asked where the result goes
    back into the variable at once: one that looks at it is there only where nothing stores to
    it (`storage`), so none is in use here. The steps of a block run before the store: one of
    theirs may be in use.
  - It is a variable of the function; or one that gets the result at once, a variable of a module
    or a field that is found by a name: `G = G + x`, `p.name = p.name + x`.

What is saved before the rest of a statement is a variable of the output, and not handed over. So
nothing here runs before the call and changes the variable. Whatever other operand reads a variable
that is handed over is saved, too: the function may empty it before that operand is worked out.
Whether `q.name` is `p.name` is not always known. Then it is saved as well, one copy where it would
take two not to hand `p.name` over.

Where the value of such an operand may be the text of the variable itself, as in `t + t`, saving it
copies that text. So nothing is won, and the variable is lent."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from tpy_mir import BodyId, Branch, Invoke, MirBody, MirResult, Storage
from tpy_mir import Return as Leave
from tpy_thir import (
    Block, Borrow, Call, Convert, Copy, FunctionDecl, Index, Literal, Local, Logic, Move, Op, Place,
    Read, Stmt, Store, Value, never_modified, operands, values_in, walk,
)

from .blocks import leads_to
from .refers import variable
from .saves import Operands, costly, may_be_shared, parts

# From the first to behind the last of the reads in a statement, as they are counted there.
_Span = tuple[int, int]


def moves(index: Index, fn: FunctionDecl, body: MirBody, seen: Mapping[Place, Sequence[str]],
          within: Mapping[BodyId, range], ran: Operands, result: MirResult) -> None:
    """Fills `moves` of one function, whose `storage` is there, and adds to what `ran` saves.
    `seen`: which variables look at another one. `within`: the numbers in each list."""
    _Moves(index, fn, body, seen, within, ran, result).run()


@dataclass(frozen=True)
class _Operand:
    """One that may be taken over, if nobody else needs it.

      `spans`: where the reads of each operand of the call are.
      `stored`: the variable that gets the result at once, if there is one.
    """
    value: Value
    call: Call
    spans: tuple[_Span, ...]
    stored: Place | None


class _Statement:
    """The reads in the values of one statement and the operands that its calls may take over.
    `adopted`: which these are (`Operands`). `stored`: the variable that it stores to."""

    def __init__(self, adopted: Mapping[int, tuple[Value, ...]], values: Iterable[Value],
                 stored: Place | None) -> None:
        self.adopted, self.stored = adopted, stored
        self.count = 0
        self.reads: dict[Place, list[int]] = {}
        self.operands: list[_Operand] = []
        for v in values:
            self.value(v, stored)

    def value(self, v: Value, stored: Place | None = None) -> _Span:
        first = self.count
        if isinstance(v, Read):
            self.reads.setdefault(v.place, []).append(self.count)
            self.count += 1
        if isinstance(v, (Op, Convert, Call, Read, Borrow, Move, Copy)):
            spans = {a.number: self.value(a) for a in operands(v)}
            if isinstance(v, Call):
                assert v.number is not None
                self.operands += [_Operand(a, v, tuple(spans[b.number] for b in v.args), stored)
                                  for a in self.adopted.get(v.number, ())]
        elif isinstance(v, Logic):
            self.value(v.a)
            self.value(v.b)
        elif isinstance(v, Block):
            # How often a round of a loop reads something `read_later` sees.
            for s, values in _statements(v.body):
                for part in values:
                    self.value(part, _stored(s))
            self.value(v.value)
        elif not isinstance(v, Literal):
            raise TypeError(f"no rule for what this reads: {v!r}")
        return first, self.count

    def within(self, p: Place, spans: Iterable[_Span]) -> int:
        """How often a variable is read there."""
        at = self.reads[p]
        return sum(bisect_left(at, end) - bisect_left(at, first) for first, end in spans)


class _Moves:
    def __init__(self, index: Index, fn: FunctionDecl, body: MirBody,
                 seen: Mapping[Place, Sequence[str]], within: Mapping[BodyId, range],
                 ran: Operands, result: MirResult) -> None:
        self.index, self.fn, self.blocks = index, fn, body.blocks
        self.ran, self.result = ran, result
        self.typing, self.saved = ran.typing, ran.saved
        # Where a variable is looked at. A parameter looks at one in the whole function.
        whole = within[BodyId()]
        self.looked = {p: _joined(within[result.slots[n].body] if n in result.slots else whole
                                  for n in names) for p, names in seen.items()}

    def run(self) -> None:
        # Those that are handed over if nothing reads them later, and those without a name.
        open_yet: list[tuple[_Operand, str]] = []
        nameless: list[Value] = []
        for s, values in _statements(self.fn.statements):
            found = _Statement(self.ran.adopted, values, _stored(s))
            for o in found.operands:
                assert o.value.number is not None
                if isinstance(o.value, Read) and self.nobody_looks(o, o.value, found):
                    if isinstance(o.value.place, Local):
                        open_yet.append((o, o.value.place.name))
                        continue
                    self.answer(o, o.value, o.stored == o.value.place)
                elif isinstance(o.value, Read):
                    self.answer(o, o.value, False)
                else:
                    nameless.append(o.value)
        bits: dict[str, int] = {}
        for _, name in open_yet:
            bits.setdefault(name, 1 << len(bits))
        later = self.read_later(bits) if bits else {}
        for o, name in open_yet:
            assert isinstance(o.value, Read) and o.call.number is not None
            # A call that no way leads to is not in the blocks.
            read = later.get(o.call.number)
            self.answer(o, o.value, read is not None and not read & bits[name])
        # Some of these are saved only now.
        self.saved = self.ran.saved
        for v in nameless:
            assert v.number is not None
            self.result.moves.put(v.number, self.is_new(v))

    def answer(self, o: _Operand, v: Read, yes: bool) -> None:
        assert v.number is not None
        self.result.moves.put(v.number, yes)
        if yes:
            self.ran.before_hand_over(o.call, v)

    def is_new(self, v: Value) -> bool:
        t = self.typing.value(v)
        assert t is not None
        # A constant text is written as a view.
        return (v.number not in self.saved and never_modified(t)
                and not isinstance(v, Literal) and not may_be_shared(self.index, v))

    def nobody_looks(self, o: _Operand, v: Read, here: _Statement) -> bool:
        """Whether nothing needs the old value at the moment the call runs."""
        p, others = v.place, [(a, span) for a, span in zip(o.call.args, o.spans) if a is not v]
        t = self.typing.place(p)
        assert t is not None
        if (v.number in self.saved or not _by_name(p)
                or here.stored != p and self.looked_at(p, o.call)
                or not never_modified(t)
                or isinstance(p, Local) and self.result.storage[p.name] is not Storage.OWN):
            return False
        return (len(here.reads[p]) - here.within(p, (span for _, span in others)) == 1
                and not any(self.may_be(a, p, here.within(p, (span,))) for a, span in others))

    def looked_at(self, p: Place, call: Call) -> bool:
        """Whether a variable that looks at `p` is there when the call runs."""
        assert call.number is not None
        ranges = self.looked.get(p, [])
        k = bisect_right(ranges, call.number, key=lambda r: r.start)
        return k > 0 and call.number in ranges[k - 1]

    def may_be(self, a: Value, p: Place, reads: int) -> bool:
        """Whether the value of an operand that reads `p` so many times may be the text of `p`.
        One that is saved anyway has a value of its own."""
        return (bool(reads) and a.number not in self.saved
                and costly(self.index, self.typing.value(a)) and may_be_shared(self.index, a))

    def read_later(self, bits: dict[str, int]) -> dict[int, int]:
        """For each call, by its number, which of these variables may be read once it is done,
        before anything stores to them. A set of them is the bits of one number."""
        # Of each block what it reads first, and what it stores to.
        reads, stores = [0] * len(self.blocks), [0] * len(self.blocks)
        before: list[list[int]] = [[] for _ in self.blocks]
        for k, b in enumerate(self.blocks):
            for end in leads_to(b.end):
                before[end].append(k)
            stores[k] = _bit(b.end.into, bits) if isinstance(b.end, Invoke) else 0
            reads[k] = _read(b.end.what if isinstance(b.end, Invoke) else
                             b.end.cond if isinstance(b.end, Branch) else
                             b.end.value if isinstance(b.end, Leave) else None, bits)
            for s in reversed(b.statements):
                if not isinstance(s, Store):
                    raise TypeError(f"no rule for what this reads: {s!r}")
                written = _bit(s.place, bits)
                stores[k] |= written
                reads[k] = reads[k] & ~written | _read(s.value, bits)
        live = list(reads)
        todo = [k for k, found in enumerate(live) if found]
        while todo:
            k = todo.pop()
            for j in before[k]:
                more = live[k] & ~stores[j] & ~live[j]
                if more:
                    live[j] |= more
                    todo.append(j)
        return {b.end.what.number: live[b.end.ok] for b in self.blocks
                if isinstance(b.end, Invoke) and isinstance(b.end.what, Call)
                and b.end.what.number is not None}


def _statements(body: Iterable[Stmt]) -> Iterable[tuple[Stmt, list[Value]]]:
    """All statements in the lists of others, too, each with its values. Where a block is all of
    a value, its steps are statements of their own, as nothing around them is half worked out,
    and what stands after them is the value. The steps of a block further inside a value are part
    of the statement around it. In no order."""
    todo = [*body]
    while todo:
        s = todo.pop()
        values, lists = parts(s)
        for inside in lists:
            todo += inside
        left = []
        for v in values:
            while isinstance(v, Block):
                todo += v.body
                v = v.value
            left.append(v)
        yield s, left


def _by_name(p: Place) -> bool:
    """Whether the place is found without a call, so that it is the same one each time."""
    return all(isinstance(v, Read) and variable(v.place) is not None for v in values_in(p))


def _joined(ranges: Iterable[range]) -> list[range]:
    """The numbers of all, in their order. Of two lists one is inside the other, or they are
    apart."""
    out: list[range] = []
    for r in sorted(ranges, key=lambda r: (r.start, -r.stop)):
        if not out or r.start >= out[-1].stop:
            out.append(r)
    return out


def _stored(s: Stmt) -> Place | None:
    """The variable that takes what the statement works out, with nothing done before."""
    return s.place if isinstance(s, Store) and not isinstance(s.value, Block) else None


def _bit(p: Place | None, bits: dict[str, int]) -> int:
    return bits.get(p.name, 0) if isinstance(p, Local) else 0


def _read(v: Value | None, bits: dict[str, int]) -> int:
    found = 0
    for n in walk(v) if v is not None else ():
        if isinstance(n, Read):
            found |= _bit(n.place, bits)
    return found
