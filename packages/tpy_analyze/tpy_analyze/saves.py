"""Which operands are worked out before the rest, and how each value can fail.

Python runs operands one after another, an output may run them in any order. So there is
one rule, for calls and operators alike: an operand is saved when it conflicts with
something that runs after it. It is saved as a whole, at the start of the smallest unit
around it: a statement, a condition, a number that a loop counts by, the right side of an
`and` or `or`, the value of a block. What runs before a saved operand and conflicts with
it is saved too, as the saved one is a part of what comes later.

A value that is expensive to copy, such as an `int` or a text, is given to a function without a copy
where a variable holds it, and stays the same until the function is done. The call itself may change
a variable of the module: then it is saved, too. So is what a native function gives, whose C++ may
hand out what such a variable holds. Nobody but the function around it changes a local, and anything
else that is worked out is new.

An operand that a native function takes over may be gone before the others are worked out, as C++
says nothing of their order. So whatever reads the variable that is handed over is saved, too
(`before_hand_over`). What runs before that and conflicts with it is saved already, as it conflicts
with something that runs after it."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

from tpy_mir import Keep, MirResult, Saves
from tpy_thir import (
    Block, Break, Call, Continue, Convert, Count, ExprStmt, ForEach, FunctionDecl, If, Index,
    Literal, Logic, Op, Read, Return, Stmt, Store, Typing, Value, While, expensive_to_copy,
    gives_new, operands,
)

from .does import NOTHING, Does, Doing, told


def may_be_shared(index: Index, v: Value) -> bool:
    """Whether what `v` gives may be the value that a variable holds, not a new one. Asked of a
    value that is expensive to copy."""
    if isinstance(v, Call):
        return not gives_new(index, v)
    # A block without statements prints as its value alone, which may be a variable.
    if isinstance(v, (Read, Block)):
        return True
    if isinstance(v, (Literal, Op, Convert)):
        return False
    raise TypeError(f"nothing says whether the value that this gives is new: {v!r}")


def parts(s: Stmt) -> tuple[tuple[Value, ...], tuple[tuple[Stmt, ...], ...]]:
    """The values that a statement works out itself, in their order, and the lists inside it."""
    if isinstance(s, If):
        return (s.cond,), (s.then, s.orelse)
    if isinstance(s, While):
        return (s.cond,), (s.body,)
    if isinstance(s, ForEach) and isinstance(s.source, Count):
        return (s.source.start, s.source.stop, s.source.step), (s.body,)
    if isinstance(s, (Store, ExprStmt, Return)):
        return (s.value,) if s.value is not None else (), ()
    if isinstance(s, (Break, Continue)):
        return (), ()
    raise TypeError(f"no rule for the values of {s!r}")


@dataclass
class _Unit:
    """What is known so far about the operands of one unit (see above), each by its number.

      `ran`: all of them, in the order they run, with how each is kept if it is saved.
      `saved`: those that run before the rest.
      `key`: the number that the answer is given for.
    """
    key: int
    ran: list[tuple[int, Keep]] = field(default_factory=list)
    saved: set[int] = field(default_factory=set)


class Operands:
    """Fills `fails` of one function, and `saves` once it is known what is handed over. Decides
    which operands a native function may take over at all.

      `onward`: what is done from a statement on to the end of its list, by the number of the
          statement or of the value that stands after those of a block.
      `whole`: what the function does.
      `units`: all of them.
      `adopted`: of each call that may take operands over, by its number, which ones. A value
          that is cheap to copy has nothing to take over, whatever the function declares.
      `lent`: of each operand of such a call, by its number, what it does and the unit that it
          is part of.
    """

    def __init__(self, doing: Doing, fn: FunctionDecl, result: MirResult) -> None:
        self.doing, self.result = doing, result
        self.locals, self.typing = doing.locals(fn), Typing(doing.index, fn)
        self.onward: dict[int, Does] = {}
        self.units: list[_Unit] = []
        self.adopted: dict[int, tuple[Value, ...]] = {}
        self.lent: dict[int, tuple[Does, _Unit]] = {}
        self.whole = self.body(fn.statements)

    def body(self, statements: Iterable[Stmt], value: Value | None = None) -> Does:
        """`value`: what stands after the statements of a block."""
        done = [(s, self.statement(s)) for s in statements]
        later = NOTHING
        if value is not None:
            assert value.number is not None
            later = self.onward[value.number] = self.unit(value, value.number)
        for s, does in reversed(done):
            later |= does
            assert s.number is not None
            self.onward[s.number] = later
        return later

    def statement(self, s: Stmt) -> Does:
        assert s.number is not None
        done = self.doing.of_node(s, self.locals, self.typing)
        values, bodies = parts(s)
        for v in values:
            key = s.number if isinstance(s, (Store, ExprStmt, Return)) else v.number
            assert key is not None
            done |= self.unit(v, key)
        for body in bodies:
            done |= self.body(body)
        return done

    def unit(self, v: Value, key: int) -> Does:
        unit = _Unit(key)
        self.units.append(unit)
        return self.value(v, unit)

    def before_hand_over(self, call: Call, v: Read) -> None:
        """Saves what reads the variable of `v`, an operand of `call` that it takes over."""
        gone = Does(writes=self.doing.of_node(v, self.locals, self.typing).reads)
        for a in call.args:
            assert a.number is not None
            does, unit = self.lent[a.number]
            if a is not v and self.doing.may_change(gone, does):
                unit.saved.add(a.number)

    def tell(self) -> None:
        for unit in self.units:
            self.result.saves.put(unit.key, Saves(tuple(
                (n, keep) for n, keep in unit.ran if n in unit.saved)))

    @property
    def saved(self) -> set[int]:
        return {n for unit in self.units for n in unit.saved}

    def value(self, v: Value, unit: _Unit) -> Does:
        """What `v`, a part of `unit`, does."""
        own = self.doing.of_node(v, self.locals, self.typing)
        if isinstance(v, (Op, Convert, Call)):
            assert v.number is not None
            if own.fails or isinstance(v, Call):
                self.result.fails.put(v.number, told(own.fails))
            native = self.doing.index.functions[v.target.func].native if isinstance(
                v, Call) else None
            done, costly = [], set()
            for a in operands(v):
                assert a.number is not None
                does, t = self.value(a, unit), self.typing.value(a)
                assert t is not None
                expensive = expensive_to_copy(self.doing.index, t)
                done.append((a.number, does))
                if expensive:
                    costly.add(a.number)
                # A read is saved because the variable changes later: a view would change, too.
                unit.ran.append((a.number, Keep.OWN if expensive else Keep.VALUE))
                if (isinstance(v, Call) and expensive and may_be_shared(self.doing.index, a)
                        and self.doing.may_change(own, does)):
                    unit.saved.add(a.number)
            if isinstance(v, Call) and native is not None:
                adopted = tuple(a for k, a in enumerate(v.args)
                                if k in native.adopts and a.number in costly)
                if adopted:
                    self.adopted[v.number] = adopted
                    self.lent |= {n: (does, unit) for n, does in done}
            later = NOTHING
            for n, does in reversed(done):
                if self.doing.conflict(does, later):
                    unit.saved.add(n)
                later |= does
            return later | own
        if isinstance(v, Logic):
            assert v.b.number is not None
            return self.value(v.a, unit) | self.unit(v.b, v.b.number)
        if isinstance(v, Block):
            return self.body(v.body, v.value)
        if isinstance(v, (Literal, Read)):
            return own
        raise TypeError(f"no rule for the operands of {v!r}")
