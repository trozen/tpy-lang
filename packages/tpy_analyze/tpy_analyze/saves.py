"""Which operands are worked out before the rest, and how each value can fail.

Python runs operands one after another, an output may run them in any order. So there is
one rule, for calls and operators alike: an operand is saved when it conflicts with
something that runs after it. It is saved as a whole, at the start of the smallest unit
around it: a statement, a condition, a number that a loop counts by, the right side of an
`and` or `or`, the value of a block. What runs before a saved operand and conflicts with
it is saved too, as the saved one is a part of what comes later."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

from tpy_mir import Keep, MirResult, Saves
from tpy_thir import (
    Block, Break, Call, Continue, Convert, Count, ExprStmt, ForEach, FunctionDecl, If, Literal,
    Logic, Op, Read, Return, Stmt, Store, Typing, Value, While, operands,
)

from .does import NOTHING, Does, Doing, told


@dataclass
class _Unit:
    """What is known so far about the operands of one unit (see above), each by its number.

      `ran`: all of them, in the order they run.
      `saved`: those that run before the rest.
    """
    ran: list[int] = field(default_factory=list)
    saved: set[int] = field(default_factory=set)


class Operands:
    """Fills `saves` and `fails` of one function."""

    def __init__(self, doing: Doing, fn: FunctionDecl, result: MirResult) -> None:
        self.doing, self.result = doing, result
        self.locals, self.typing = doing.locals(fn), Typing(doing.index, fn)
        self.body(fn.statements)

    def body(self, statements: Iterable[Stmt]) -> Does:
        done = NOTHING
        for s in statements:
            done |= self.statement(s)
        return done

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
        # The analysis takes numbers and bools only, each kept by its value.
        self.result.saves.put(key, Saves(tuple(
            (n, Keep.VALUE) for n in unit.ran if n in unit.saved)))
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
                done.append((a.number, self.value(a, unit)))
                unit.ran.append(a.number)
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
            assert v.value.number is not None
            return self.body(v.body) | self.unit(v.value, v.value.number)
        if isinstance(v, (Literal, Read)):
            return own
        raise TypeError(f"no rule for the operands of {v!r}")
