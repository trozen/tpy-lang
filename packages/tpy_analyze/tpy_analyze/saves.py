"""Which operands are worked out before the rest, and how each value can fail.

Python runs operands one after another, an output may run them in any order. So there is
one rule, for calls and operators alike: an operand is saved when it conflicts with
something that runs after it. It is saved as a whole, at the start of the smallest unit
around it: a statement, a condition, a number that a loop counts by, the right side of an
`and` or `or`, the value of a block. What runs before a saved operand and conflicts with
it is saved too, as the saved one is a part of what comes later.

A value that is expensive to copy, such as an `int`, is given to a function without a copy where a
variable holds it, and stays the same until the function is done. The call itself may change a
variable of the module: then it is saved, too. So is what a native function gives, whose C++ may
hand out what such a variable holds. Nobody but the function around it changes a local, and anything
else that is worked out is new."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

from tpy_mir import Keep, MirResult, Saves
from tpy_thir import (
    Block, Break, Call, Continue, Convert, Count, ExprStmt, ForEach, FunctionDecl, If, Index,
    Literal, Local, Logic, Op, Read, Return, Stmt, Store, Typing, Value, While, expensive_to_copy,
    operands,
)

from .does import NOTHING, Does, Doing, told


def may_be_shared(index: Index, v: Value) -> bool:
    """Whether what `v` gives may be the value that a variable holds, not a new one. Asked of a
    value that is expensive to copy."""
    if isinstance(v, Call):
        return index.functions[v.target.func].native is not None
    # A block without statements prints as its value alone, which may be a variable.
    if isinstance(v, (Read, Block)):
        return True
    if isinstance(v, (Literal, Op, Convert)):
        return False
    raise TypeError(f"nothing says whether the value that this gives is new: {v!r}")


@dataclass
class _Unit:
    """What is known so far about the operands of one unit (see above), each by its number.

      `ran`: all of them, in the order they run, with how each is kept if it is saved.
      `saved`: those that run before the rest.
    """
    ran: list[tuple[int, Keep]] = field(default_factory=list)
    saved: set[int] = field(default_factory=set)


class Operands:
    """Fills `saves` and `fails` of one function.

      `stays`: the stores to a local, by their numbers, of what a variable holds that nothing
          writes from there to the end of the list that the store stands in.
    """

    def __init__(self, doing: Doing, fn: FunctionDecl, result: MirResult) -> None:
        self.doing, self.result = doing, result
        self.locals, self.typing = doing.locals(fn), Typing(doing.index, fn)
        self.stays: set[int] = set()
        self.body(fn.statements)

    def body(self, statements: Iterable[Stmt], value: Value | None = None) -> Does:
        """`value`: what stands after the statements of a block."""
        done = [(s, self.statement(s)) for s in statements]
        later = NOTHING
        if value is not None:
            assert value.number is not None
            later = self.unit(value, value.number)
        for s, does in reversed(done):
            if (isinstance(s, Store) and isinstance(s.place, Local) and isinstance(s.value, Read)
                    and not self.doing.may_change(
                        later, self.doing.of_node(s.value, self.locals, self.typing))):
                assert s.number is not None
                self.stays.add(s.number)
            later |= does
        return later

    def statement(self, s: Stmt) -> Does:
        assert s.number is not None
        done = self.doing.of_node(s, self.locals, self.typing)
        if isinstance(s, (If, While)):
            assert s.cond.number is not None
            done |= self.unit(s.cond, s.cond.number)
            bodies = (s.then, s.orelse) if isinstance(s, If) else (s.body,)
            for body in bodies:
                done |= self.body(body)
        elif isinstance(s, ForEach) and isinstance(s.source, Count):
            for v in (s.source.start, s.source.stop, s.source.step):
                assert v.number is not None
                done |= self.unit(v, v.number)
            done |= self.body(s.body)
        elif isinstance(s, (Break, Continue)):
            pass
        elif isinstance(s, (Store, ExprStmt, Return)):
            if s.value is not None:
                done |= self.unit(s.value, s.number)
        else:
            raise TypeError(f"no rule for the operands of {s!r}")
        return done

    def unit(self, v: Value, key: int) -> Does:
        unit = _Unit()
        done = self.value(v, unit)
        self.result.saves.put(key, Saves(tuple(
            (n, keep) for n, keep in unit.ran if n in unit.saved)))
        return done

    def value(self, v: Value, unit: _Unit) -> Does:
        """What `v`, a part of `unit`, does."""
        own = self.doing.of_node(v, self.locals, self.typing)
        if isinstance(v, (Op, Convert, Call)):
            assert v.number is not None
            if own.fails or isinstance(v, Call):
                self.result.fails.put(v.number, told(own.fails))
            done = []
            for a in operands(v):
                assert a.number is not None
                does, t = self.value(a, unit), self.typing.value(a)
                assert t is not None
                expensive = expensive_to_copy(self.doing.index, t)
                done.append((a.number, does))
                # A read is saved because the variable changes later: a view would change, too.
                unit.ran.append((a.number, Keep.OWN if expensive else Keep.VALUE))
                if (isinstance(v, Call) and expensive and may_be_shared(self.doing.index, a)
                        and self.doing.may_change(own, does)):
                    unit.saved.add(a.number)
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
