"""Which values may be taken over. `t + x` may use the memory of the text `t`, made longer, for its
result: the library declares that `+` adopts its left operand. And a store may take over what the
variable has that it gives, `d.text = t`, of a type that is expensive to copy. This says where
nobody can notice it. Where that is not sure, the answer is no, and the value is copied.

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
  - It is not the variable that a loop counts in itself: the output still adds to that one, which
    the blocks do not show, as the counter there is always a variable of its own.

The same is asked where a store gives a variable of the function to a place with a value of its own,
but for two things. Whether the value can be modified does not matter: it lives on in the new place.
And the place is not the variable itself: `s = std::move(s)` would leave it empty.

The answer is about the read or value itself. For one that is saved before the rest of a statement
it is no: whatever takes it takes the variable that the output saves it in, without a question, as
that one is needed for this operand alone (`Saves`). A variable that something changes before the
call runs is saved, by a copy, so none that is handed over here changes meanwhile. Whatever other
operand reads a variable that is handed over is saved, too: the function may empty it before that
operand is worked out.
Whether `q.name` is `p.name` is not always known. Then it is saved as well, one copy where it
would take two not to hand `p.name` over.

Where the value of such an operand may be the text of the variable itself, as in `t + t`, saving it
copies that text. So nothing is won, and the variable is lent."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Iterable, Mapping, Sequence, Set
from dataclasses import dataclass

from tpy_mir import (
    BodyId, Branch, Counter, End, Fail, Goto, Invoke, MirBody, MirResult, Statement, Storage,
)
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
class _Taker:
    """A call or a store that may take a value over, if nobody else needs it.

      `at`: the number of what has a step of its own in the blocks: the call, or the read that a
          store gives.
      `stored`: the place that gets the result of the call at once, if there is one; that of the
          store.
      `call`: None: it is a store.
      `others`: the other operands of the call, each with where its reads are.
    """
    value: Value
    at: int
    stored: Place | None
    call: Call | None = None
    others: tuple[tuple[Value, _Span], ...] = ()


class _Statement:
    """The reads in the `values` of the statement `s`, and who may take over what in it.
    `adopted`: which operands a call may (`Operands`). `stored`: the variable that it stores to."""

    def __init__(self, adopted: Mapping[int, tuple[Value, ...]], s: Stmt,
                 values: Sequence[Value]) -> None:
        self.adopted, self.stored = adopted, _stored(s)
        self.count = 0
        self.reads: dict[Place, list[int]] = {}
        self.takers: list[_Taker] = []
        self.step(s, values)

    def step(self, s: Stmt, values: Sequence[Value]) -> None:
        for v in values:
            self.value(v, _stored(s))
        if isinstance(s, Store) and isinstance(values[0], Read):
            assert values[0].number is not None
            self.takers.append(_Taker(values[0], values[0].number, s.place))

    def value(self, v: Value, stored: Place | None = None) -> _Span:
        first = self.count
        if isinstance(v, Read):
            self.reads.setdefault(v.place, []).append(self.count)
            self.count += 1
        if isinstance(v, (Op, Convert, Call, Read, Borrow, Move, Copy)):
            spans = {a.number: self.value(a) for a in operands(v)}
            if isinstance(v, Call):
                assert v.number is not None
                self.takers += [_Taker(a, v.number, stored, v, tuple(
                    (b, spans[b.number]) for b in v.args if b is not a))
                                for a in self.adopted.get(v.number, ())]
        elif isinstance(v, Logic):
            self.value(v.a)
            self.value(v.b)
        elif isinstance(v, Block):
            # How often a round of a loop reads something `read_later` sees.
            for s, values in _statements(v.body):
                self.step(s, values)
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
        open_yet: list[tuple[_Taker, str]] = []
        nameless: list[Value] = []
        for s, values in _statements(self.fn.statements):
            found = _Statement(self.ran.adopted, s, values)
            for o in found.takers:
                if o.call is None and not self.gives(o):
                    continue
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
        later = self.read_later(bits, {o.at for o, _ in open_yet}) if bits else {}
        for o, name in open_yet:
            assert isinstance(o.value, Read)
            # What no way leads to is not in the blocks.
            read = later.get(o.at)
            self.answer(o, o.value, read is not None and not read & bits[name])
        # Some of these are saved only now.
        self.saved = self.ran.saved
        for v in nameless:
            assert v.number is not None
            self.result.moves.put(v.number, self.is_new(v))

    def gives(self, o: _Taker) -> bool:
        """Whether a store gives what a variable of the function has to a place with a value of its
        own, and a copy of it would be expensive."""
        p = o.stored
        return (isinstance(o.value, Read) and isinstance(o.value.place, Local)
                and costly(self.index, self.typing.value(o.value))
                and not (isinstance(p, Local) and self.result.storage[p.name] is Storage.VIEW))

    def answer(self, o: _Taker, v: Read, yes: bool) -> None:
        assert v.number is not None
        self.result.moves.put(v.number, yes)
        if yes and o.call is not None:
            self.ran.before_hand_over(o.call, v)

    def is_new(self, v: Value) -> bool:
        t = self.typing.value(v)
        assert t is not None
        # A constant text is written as a view.
        return (v.number not in self.saved and never_modified(t)
                and not isinstance(v, Literal) and not may_be_shared(self.index, v))

    def nobody_looks(self, o: _Taker, v: Read, here: _Statement) -> bool:
        """Whether nothing needs the old value at the moment the call or store runs."""
        p, store = v.place, o.call is None
        t = self.typing.place(p)
        assert t is not None
        if (v.number in self.saved or not _by_name(p) or store and o.stored == p
                or here.stored != p and self.looked_at(p, o.at)
                or not store and not never_modified(t)
                or isinstance(p, Local) and (self.result.storage[p.name] is not Storage.OWN
                                             or self.counts(p.name))):
            return False
        return (len(here.reads[p]) - here.within(p, (span for _, span in o.others)) == 1
                and not any(self.may_be(a, p, here.within(p, (span,))) for a, span in o.others))

    def counts(self, name: str) -> bool:
        """Whether a loop counts in this variable itself."""
        slot = self.result.slots[name] if name in self.result.slots else None
        return (slot is not None and slot.in_loop_head
                and self.result.counter[slot.at] is Counter.SAME)

    def looked_at(self, p: Place, at: int) -> bool:
        """Whether a variable that looks at `p` is there when what has the number `at` runs."""
        ranges = self.looked.get(p, [])
        k = bisect_right(ranges, at, key=lambda r: r.start)
        return k > 0 and at in ranges[k - 1]

    def may_be(self, a: Value, p: Place, reads: int) -> bool:
        """Whether the value of an operand that reads `p` so many times may be the text of `p`.
        One that is saved anyway has a value of its own."""
        return (bool(reads) and a.number not in self.saved
                and costly(self.index, self.typing.value(a)) and may_be_shared(self.index, a))

    def read_later(self, bits: dict[str, int], asked: Set[int]) -> dict[int, int]:
        """For each call and read that is asked about, by its number, which of these variables may
        be read once it is done, before anything stores to them. A set of them is the bits of one
        number."""
        # Of each block what it reads first, and what it stores to.
        reads, stores = [0] * len(self.blocks), [0] * len(self.blocks)
        before: list[list[int]] = [[] for _ in self.blocks]
        for k, b in enumerate(self.blocks):
            for end in leads_to(b.end):
                before[end].append(k)
            for s in (b.end, *reversed(b.statements)):
                read, written = _step(s, bits)
                stores[k] |= written
                reads[k] = reads[k] & ~written | read
        live = list(reads)
        todo = [k for k, found in enumerate(live) if found]
        while todo:
            k = todo.pop()
            for j in before[k]:
                more = live[k] & ~stores[j] & ~live[j]
                if more:
                    live[j] |= more
                    todo.append(j)
        found: dict[int, int] = {}
        for b in self.blocks:
            if isinstance(b.end, Invoke) and b.end.what.number is not None:
                found[b.end.what.number] = live[b.end.ok]
            if any(s.number in asked for s in b.statements):
                now = 0
                for end in leads_to(b.end):
                    now |= live[end]
                for s in (b.end, *reversed(b.statements)):
                    if s.number is not None and s.number in asked:
                        found[s.number] = now
                    read, written = _step(s, bits)
                    now = now & ~written | read
        return found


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


def _step(s: Statement | End, bits: dict[str, int]) -> tuple[int, int]:
    """Which of these variables a step of a block reads, and which it stores to after that."""
    if isinstance(s, Store):
        return _read(s.value, bits), _bit(s.place, bits)
    if isinstance(s, Invoke):
        return _read(s.what, bits), _bit(s.into, bits)
    if isinstance(s, Branch):
        return _read(s.cond, bits), 0
    if isinstance(s, Leave):
        return _read(s.value, bits), 0
    if isinstance(s, (Goto, Fail)):
        return 0, 0
    raise TypeError(f"no rule for what this reads: {s!r}")


def _bit(p: Place | None, bits: dict[str, int]) -> int:
    return bits.get(p.name, 0) if isinstance(p, Local) else 0


def _read(v: Value | None, bits: dict[str, int]) -> int:
    found = 0
    for n in walk(v) if v is not None else ():
        if isinstance(n, Read):
            found |= _bit(n.place, bits)
    return found
