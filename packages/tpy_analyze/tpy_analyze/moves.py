"""Which values may be taken over. `t + x` may use the memory of the text `t`, made longer, for its
result: the library declares that `+` adopts its left operand. And a store or a `return` may take
over what the variable or field has that it gives, `d.text = s.text`, of a type that is expensive to
copy, and so may a loop that counts up to an `int`, `range(s.n)`, as it keeps that for itself. This
says where nobody can notice it. Where that is not sure, the answer is no, and the value is copied.

What another call has just made belongs to nobody else, so it may be taken over: the result of a
function with a body, or of one that adopts itself. What a variable or a field has is handed over
where only this function has it and nobody needs it any more:

  - It can be given: a variable has a value of its own, and an object is not one that is only lent
    for reading here, as C++ would copy from that without a word.
  - Nothing before it in the statement reads it, whatever the name, but other operands of the same
    call: what ran earlier may still look at the text when the function runs. What reads it later in
    the statement, as the function that finds the place of a store, has a later step in the blocks,
    so `Needed` sees that.
  - The place that a store gives it to is not the same one: `s = std::move(s)` would leave it empty,
    and `q.text = s.text` may do that, too.
  - Nobody needs it afterwards (`Needed`): nothing reads it again before it surely gets another
    value, on any way through the function, itself or by a variable that looks at it.
  - For a call its value cannot be modified. A store, `return` or loop does not ask that: there the
    value lives on in its new place.

What others have as well, a variable of a module or a field of an object that the function is given,
is handed over only where it gets the result at once and is found by a name: `G = G + x`,
`p.name = p.name + x`. A variable that looks at it is not in use then: it would have a value of its
own (`storage`).

The answer is about the read or value itself. For one that is saved before the rest of a statement
it is no: whatever takes it takes the variable that the output saves it in, without a question, as
that one is needed for this operand alone (`Saves`). What something changes before the call runs is
saved, by a copy, so nothing that is handed over here changes meanwhile. Whatever other operand
reads what is handed over is saved, too: the function may empty it before that operand is worked
out.
Whether `q.name` is `p.name` is not always known. Then it is saved as well, one copy where it
would take two not to hand `p.name` over.

Where the value of such an operand may be the text of the variable itself, as in `t + t`, saving it
copies that text. So nothing is won, and the variable is lent."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from tpy_mir import MirBody, MirResult, Storage
from tpy_thir import (
    Block, Borrow, Call, Convert, Copy, ForEach, FunctionDecl, Literal, Local, Logic, Move,
    Op, Place, Read, Return, Stmt, Store, Value, in_new_object, never_modified, operands, values_in,
    walk,
)

from .does import Doing
from .needed import Needed
from .refers import variable
from .saves import Operands, costly, may_be_shared, parts
from .slots import Variables


def moves(doing: Doing, fn: FunctionDecl, body: MirBody, variables: Variables, ran: Operands,
          result: MirResult) -> None:
    """Fills `moves` of one function, whose `storage` is there, and adds to what `ran` saves."""
    _Moves(doing, fn, Needed(doing, fn, body, variables.given, result), ran, result).run()


@dataclass(frozen=True)
class _Taker:
    """A call, a store, a `return` or a loop over numbers that may take a value over, if nobody else
    needs it.

      `at`: the number of what has a step of its own in the blocks: the call, or the read whose
          value a store, `return` or loop takes.
      `before`: what the statement read before the call with its operands, or before that read.
          What an earlier bound of a loop read does not count: each has its value by then.
      `stored`: the place that gets the result of the call at once, if there is one; that of the
          store.
      `call`: None: it is a store, `return` or loop.
      `others`: the other operands of the call, each with what it reads.
    """
    value: Value
    at: int
    before: int
    stored: Place | None
    call: Call | None = None
    others: tuple[tuple[Value, int], ...] = ()


class _Statement:
    """What the `values` of the statement `s` read of the function's own, and who may take over what
    in it. `adopted`: which operands a call may (`Operands`).

      `reads`: what the parts read that have been gone through.
    """

    def __init__(self, needed: Needed, adopted: Mapping[int, tuple[Value, ...]], s: Stmt,
                 values: Sequence[Value]) -> None:
        self.needed, self.adopted = needed, adopted
        self.reads = 0
        self.takers: list[_Taker] = []
        self.step(s, values)

    def step(self, s: Stmt, values: Sequence[Value]) -> int:
        """Gives what the values read together, as `value` does for one."""
        found, outside = 0, self.reads
        for k, v in enumerate(values):
            if isinstance(s, ForEach):
                # Each number that a loop goes by has a variable of its own before the next is
                # worked out.
                self.reads = outside
            before = self.reads
            found |= self.value(v, _stored(s) if k == 0 else None)
            taken = isinstance(s, ForEach) or k == 0 and isinstance(s, (Store, Return))
            if taken and isinstance(v, Read):
                assert v.number is not None
                self.takers.append(_Taker(v, v.number, before,
                                          s.place if isinstance(s, Store) else None))
        self.reads |= found
        return found

    def value(self, v: Value, stored: Place | None = None) -> int:
        if isinstance(v, Literal):
            return 0
        if isinstance(v, Logic):
            return self.value(v.a) | self.value(v.b)
        if isinstance(v, Block):
            # How often a round of a loop reads something `Needed` sees.
            found = 0
            for s, values in _statements(v.body):
                found |= self.step(s, values)
            return found | self.value(v.value)
        if not isinstance(v, (Op, Convert, Call, Read, Borrow, Move, Copy)):
            raise TypeError(f"no rule for what this reads: {v!r}")
        before = self.reads
        inside = {a.number: self.value(a) for a in operands(v)}
        found = own = self.needed.reads(v)
        self.reads |= own
        for read in inside.values():
            found |= read
        if isinstance(v, Call):
            assert v.number is not None
            self.takers += [_Taker(a, v.number, before, stored, v, tuple(
                (b, inside[b.number]) for b in v.args if b is not a))
                            for a in self.adopted.get(v.number, ())]
        return found


class _Moves:
    def __init__(self, doing: Doing, fn: FunctionDecl, needed: Needed, ran: Operands,
                 result: MirResult) -> None:
        self.index, self.fn, self.needed = doing.index, fn, needed
        self.ran, self.result = ran, result
        self.typing, self.saved = ran.typing, ran.saved

    def run(self) -> None:
        # Those that are handed over if nobody needs these later, and those without a name.
        open_yet: list[tuple[_Taker, Read, int]] = []
        nameless: list[Value] = []
        for s, values in _statements(self.fn.statements):
            found = _Statement(self.needed, self.ran.adopted, s, values)
            for o in found.takers:
                v = o.value
                if not isinstance(v, Read):
                    nameless.append(v)
                elif o.call is None and not self.gives(o):
                    continue
                elif self.renewed(o, v):
                    self.answer(o, v, True)
                elif mine := self.nobody_looks(o, v):
                    open_yet.append((o, v, mine))
                else:
                    self.answer(o, v, False)
        later = self.needed.after({o.at for o, _, _ in open_yet}) if open_yet else {}
        for o, v, mine in open_yet:
            # What no way leads to is not in the blocks.
            read = later.get(o.at)
            self.answer(o, v, read is not None and not read & mine)
        # Some of these are saved only now.
        self.saved = self.ran.saved
        for v in nameless:
            assert v.number is not None
            self.result.moves.put(v.number, self.is_new(v))
        self.ran.taken = self.taken()

    def taken(self) -> set[int]:
        """What is saved of an object without a name and taken out of it, as not even the end of
        the object needs it."""
        mine = {v.number: self.needed.own(v.place) for unit in self.ran.units for v in unit.ran
                if v.number in self.saved and isinstance(v, Read) and in_new_object(v.place)
                and costly(self.index, self.typing.value(v))}
        later = self.needed.after(mine.keys()) if mine else {}
        return {n for n, held in mine.items() if held and n in later and not later[n] & held}

    def gives(self, o: _Taker) -> bool:
        """Whether a store, `return` or loop gives a value that is expensive to copy to a place with
        a value of its own."""
        p = o.stored
        return (costly(self.index, self.typing.value(o.value))
                and not (isinstance(p, Local) and self.result.storage[p.name] is Storage.VIEW))

    def answer(self, o: _Taker, v: Read, yes: bool) -> None:
        assert v.number is not None
        self.result.moves.put(v.number, yes)
        if yes and o.call is not None:
            self.ran.before_hand_over(o.call, v, self.needed.followed)

    def is_new(self, v: Value) -> bool:
        t = self.typing.value(v)
        assert t is not None
        # A constant text is written as a view.
        return (v.number not in self.saved and never_modified(t)
                and not isinstance(v, Literal) and not may_be_shared(self.index, v))

    def may_give(self, o: _Taker, v: Read) -> bool:
        """Whether there is something to take over where `v` reads, and it may be taken from
        there."""
        p, t = v.place, self.typing.value(v)
        assert t is not None
        if v.number in self.saved or o.call is not None and not never_modified(t):
            return False
        if self.typing.readonly(p):
            return False
        return not isinstance(p, Local) or self.result.storage[p.name] is Storage.OWN

    def renewed(self, o: _Taker, v: Read) -> bool:
        """Whether a place that others may have, too, gets the result of the call at once."""
        return (o.call is not None and o.stored == v.place and not isinstance(v.place, Local)
                and _by_name(v.place) and self.may_give(o, v)
                and not any(self.may_be_it(a) and any(
                    isinstance(n, Read) and n.place == v.place for n in walk(a))
                    for a, _ in o.others))

    def nobody_looks(self, o: _Taker, v: Read) -> int:
        """What `v` reads, if it is the function's own and nothing needs it at the moment the call,
        store, `return` or loop runs, else 0."""
        mine = self.needed.own(v.place)
        if (not self.may_give(o, v) or o.before & mine
                or o.call is None and o.stored is not None and self.needed.holds(o.stored) & mine
                or any(read & mine and self.may_be_it(a) for a, read in o.others)):
            return 0
        return mine

    def may_be_it(self, a: Value) -> bool:
        """Whether the value of an operand may be the text itself that it reads. One that is saved
        anyway has a value of its own."""
        return (a.number not in self.saved and costly(self.index, self.typing.value(a))
                and may_be_shared(self.index, a))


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


def _stored(s: Stmt) -> Place | None:
    """The variable that takes what the statement works out, with nothing done before."""
    return s.place if isinstance(s, Store) and not isinstance(s.value, Block) else None
