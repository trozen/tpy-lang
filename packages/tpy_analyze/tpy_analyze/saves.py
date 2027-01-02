"""Which operands are worked out before the rest, and how each value can fail.

Python runs operands one after another, an output may run them in any order. So there is
one rule, for calls and operators alike: an operand is saved when it conflicts with
something that runs after it. It is saved as a whole, at the start of the smallest unit
around it: a statement, a condition, a number that a loop counts by, the right side of an
`and` or `or`, the value of a block. A condition runs again in each round, and a right side only
sometimes, and so does what is saved in it. What runs before a saved operand and conflicts with
it is saved too, as the saved one is a part of what comes later. A store works out its value
first and then finds its place: in `p.next().n = p.n` the call may change what was read, so the two
are operands of one unit.

A reference that is saved needs the object it refers to: `same(P(1))` may give the new object back,
which is saved before it then. A new object that lives on after the statement is made before it, so
that is saved as well. An output cannot give a reference or a view out of steps inside a value: C++
would copy the object, and the text, which is gone with the steps, so that `s = pick(p, k).name` would
look at nothing. So where a statement works out a reference, or gives a value to a variable that only
looks at it, what is saved stands before the statement.

A value that is expensive to copy, such as an `int` or a text, is given to a function without a copy
where a variable holds it, and stays the same until the function is done. The call itself may change
a variable of the module: then it is saved, too. So is what a native function gives, whose C++ may
hand out what such a variable holds. Nobody but the function around it changes a local, and anything
else that is worked out is new. An object that is handed over is still where it was while the other
operands run, so it is the call, too, that takes it away.

An operand that a native function takes over may be gone before the others are worked out, as C++
says nothing of their order. So whatever reads the variable or field that is handed over is saved,
too, also where it does that through one that looks at it (`before_hand_over`). What runs before that
and conflicts with it is saved already, as it conflicts with something that runs after it."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace

from tpy_mir import BodyId, Keep, MirResult, Saves, Storage
from tpy_thir import (
    Block, Borrow, Break, Call, ClassType, Continue, Convert, Copy, Count, ExprStmt, ForEach,
    FunctionDecl, If, Index, Literal, Local, Logic, Move, Op, Read, Ref, Return, Stmt, Store, Type,
    Value, While, expensive_to_copy, gives_constant, gives_new, new_object, operands,
    values_in, view_can_change,
)

from .blocks import VALUES
from .does import NOTHING, Does, Doing, told


def costly(index: Index, t: Type | None) -> bool:
    """Whether it is a type of values that are expensive to copy. An object is no value."""
    return isinstance(t, VALUES) and expensive_to_copy(index, t)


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


def stays(index: Index, t: Type, v: Value) -> bool:
    """Whether what `v` gives, of the type `t`, is there as long as the program, so that a view of
    it is enough wherever it is kept."""
    return view_can_change(t) and (isinstance(v, Literal) or gives_constant(index, v))


def parts(s: Stmt) -> tuple[tuple[Value, ...], tuple[tuple[Stmt, ...], ...]]:
    """The values that a statement works out itself, in their order, and the lists inside it."""
    if isinstance(s, If):
        return (s.cond,), (s.then, s.orelse)
    if isinstance(s, While):
        return (s.cond,), (s.body,)
    if isinstance(s, ForEach) and isinstance(s.source, Count):
        return (s.source.start, s.source.stop, s.source.step), (s.body,)
    if isinstance(s, Store):
        return (s.value, *values_in(s.place)), ()
    if isinstance(s, (ExprStmt, Return)):
        return (s.value,) if s.value is not None else (), ()
    if isinstance(s, (Break, Continue)):
        return (), ()
    raise TypeError(f"no rule for the values of {s!r}")


@dataclass
class _Unit:
    """What is known so far about the operands of one unit (see above).

      `ran`: all of them, in the order they run. What the unit is for is the last, but where
          a store has to find its place after it.
      `saved`: those that run before the rest, each by its number.
      `key`: the number that the answer is given for.
      `lends`: it gives a reference to an object.
      `given`: the local or parameter that a store gives it to.
    """
    key: int
    lends: bool
    given: str | None = None
    ran: list[Value] = field(default_factory=list)
    saved: set[int] = field(default_factory=set)


class Operands:
    """Fills `fails` of one function, which has its `slots`, and `saves` once it is known what is
    handed over. Decides which operands a native function may take over at all.

      `onward`: what is done from a statement on to the end of its list, by the number of the
          statement or of the value that stands after those of a block. Only for those where a
          variable is declared that could look at what another one holds.
      `whole`: what the function does.
      `units`: all of them.
      `adopted`: of each call that may take operands over, by its number, which ones. A value
          that is cheap to copy has nothing to take over, whatever the function declares.
      `lent`: of each operand of such a call, by its number, what it does and the unit that it
          is part of.
      `taken`: what is saved of an object without a name and may be taken out of it, by its
          number. `moves` tells that.
    """

    def __init__(self, doing: Doing, fn: FunctionDecl, result: MirResult) -> None:
        self.doing, self.result = doing, result
        self.here = doing.refers(fn)
        self.typing = self.here.typing
        self.onward: dict[int, Does] = {}
        self.declares = {result.slots[v.name].at for v in fn.locals
                         if v.name in result.slots and costly(doing.index, v.type)}
        self.units: list[_Unit] = []
        self.adopted: dict[int, tuple[Value, ...]] = {}
        self.lent: dict[int, tuple[Does, _Unit]] = {}
        self.taken: set[int] = set()
        self.whole = self.body(fn.statements)

    def body(self, statements: Iterable[Stmt], value: Value | None = None) -> Does:
        """`value`: what stands after the statements of a block."""
        done = [(s, self.statement(s)) for s in statements]
        later = NOTHING
        if value is not None:
            assert value.number is not None
            later = self.unit((value,), value.number)
            self.from_here(value.number, later)
        for s, does in reversed(done):
            later |= does
            assert s.number is not None
            self.from_here(s.number, later)
        return later

    def from_here(self, at: int, does: Does) -> None:
        if at in self.declares:
            self.onward[at] = does

    def statement(self, s: Stmt) -> Does:
        assert s.number is not None
        done = self.doing.of_node(s, self.here)
        values, bodies = parts(s)
        if isinstance(s, (Store, ExprStmt, Return)):
            if values:
                given = s.place.name if isinstance(s, Store) and isinstance(s.place, Local) else None
                done |= self.unit(values, _number(s), given)
        else:
            for v in values:
                done |= self.unit((v,), _number(v))
        for body in bodies:
            done |= self.body(body)
        return done

    def unit(self, values: Sequence[Value], key: int, given: str | None = None) -> Does:
        """`values`: what the unit is for, and after it by which value a store finds its place."""
        unit = _Unit(key, isinstance(self.typing.value(values[0]), Ref), given)
        self.units.append(unit)
        if len(values) == 1:
            [(v, does)] = self.each(values, unit)
            return does | self.goes(v)
        return self.in_turn(self.each(values, unit), unit)

    def before_hand_over(self, call: Call, v: Read, followed: Callable[[int], int]) -> None:
        """Saves what reads the variable or field of `v`, an operand of `call` that it takes over.
        `followed`: all that is read where something is (`Needed`)."""
        gone = Does(writes=self.doing.of_node(v, self.here).reads)
        for a in call.args:
            assert a.number is not None
            does, unit = self.lent[a.number]
            does = replace(does, reads=followed(does.reads))
            if a is not v and self.doing.may_change(gone, does, self.here):
                unit.saved.add(a.number)

    def tell(self) -> None:
        """What is saved in the end. `slots` and `storage` have to be there."""
        for unit in self.units:
            saved, objects = set(unit.saved), 0
            for v in unit.ran:
                if v.number in unit.saved and isinstance(self.typing.value(v), Ref):
                    objects |= self.here.of(v)
            needed = self.here.held_by(objects)
            for v in unit.ran:
                # A new object is there before a reference to it is kept, and before a statement
                # after which it lives on.
                made = self.made_here(v)
                if made is not None and (made in needed or self.result.slots[made].body
                                         != BodyId(v.number)):
                    saved.add(_number(v))
            operands = tuple((_number(v), self.keep(v)) for v in unit.ran if v.number in saved)
            storage = self.result.storage
            looks = unit.lends or unit.given in storage and storage[unit.given] is Storage.VIEW
            self.result.saves.put(unit.key, Saves(operands, bool(operands) and looks))

    def made_here(self, v: Value) -> str | None:
        """The variable of a new object that `v` lends, which nothing holds a place for."""
        store = new_object(v)
        if store is None or not isinstance(store.place, Local):
            return None
        return None if self.result.slots[store.place.name].optional else store.place.name

    def keep(self, v: Value) -> Keep:
        t = self.typing.value(v)
        if isinstance(t, ClassType) or self.made_here(v) is not None:
            return Keep.OBJECT
        if isinstance(t, Ref):
            return Keep.REF
        assert t is not None
        if not costly(self.doing.index, t):
            return Keep.VALUE
        if v.number in self.taken:
            return Keep.TAKEN
        # Any other read is saved because the variable changes later: a view would change, too.
        return Keep.VIEW if stays(self.doing.index, t, v) else Keep.OWN

    @property
    def saved(self) -> set[int]:
        return {n for unit in self.units for n in unit.saved}

    def each(self, values: Iterable[Value], unit: _Unit) -> list[tuple[Value, Does]]:
        """Goes through operands of `unit` that run one after another. Gives what each does."""
        done = []
        for v in values:
            done.append((v, self.value(v, unit)))
            unit.ran.append(v)
        return done

    def in_turn(self, done: list[tuple[Value, Does]], unit: _Unit) -> Does:
        """Saves each that conflicts with a later one. Gives what they do together."""
        later = NOTHING
        for v, does in reversed(done):
            if self.doing.conflict(does, later, self.here):
                unit.saved.add(_number(v))
            later |= does
        return later

    def goes(self, v: Value) -> Does:
        """What it does to an object that `v` gives away. That is no step of its own: the object
        is where it was until whoever takes it runs."""
        return self.doing.of_node(v, self.here) if isinstance(v, Move) else NOTHING

    def value(self, v: Value, unit: _Unit) -> Does:
        """What `v`, a part of `unit`, does, but for what `goes`."""
        if isinstance(v, Logic):
            return self.value(v.a, unit) | self.unit((v.b,), _number(v.b))
        if isinstance(v, Block):
            return self.body(v.body, v.value)
        if isinstance(v, Literal):
            return NOTHING
        if not isinstance(v, (Op, Convert, Call, Read, Borrow, Move, Copy)):
            raise TypeError(f"no rule for the operands of {v!r}")
        own, done = self.doing.of_node(v, self.here), self.each(operands(v), unit)
        if own.fails or isinstance(v, Call):
            self.result.fails.put(_number(v), told(own.fails))
        if isinstance(v, Call):
            for a in v.args:
                own |= self.goes(a)
            self.arguments(v, own, done, unit)
        before = self.in_turn(done, unit)
        return before if isinstance(v, Move) else before | own

    def arguments(self, v: Call, own: Does, done: list[tuple[Value, Does]], unit: _Unit) -> None:
        """Saves what the call itself may change while the function still looks at it, and finds
        what it may take over."""
        index = self.doing.index
        expensive = {_number(a): a for a, _ in done
                     if costly(index, self.typing.value(a))}
        for a, does in done:
            if (a.number in expensive and may_be_shared(index, a)
                    and self.doing.may_change(own, does, self.here)):
                unit.saved.add(_number(a))
        native = index.functions[v.target.func].native
        adopted = tuple(a for k, a in enumerate(v.args) if native is not None
                        and k in native.adopts and a.number in expensive)
        if adopted:
            self.adopted[_number(v)] = adopted
            self.lent |= {_number(a): (does, unit) for a, does in done}


def _number(v: Value | Stmt) -> int:
    assert v.number is not None
    return v.number
