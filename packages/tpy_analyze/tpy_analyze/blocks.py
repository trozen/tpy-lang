"""The body of a function as blocks: every operand that does something has a step of
its own, in Python's order, and what may fail ends its block. It is made from THIR
alone, before anything is found out about the function, so it is also where a program
stops that has something no pass knows: what gets through here has a rule everywhere."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Set
from dataclasses import dataclass, field, replace

from tpy_mir import (
    SIGNS, BasicBlock, Branch, Catch, End, Fail, Gathered, Goto, Invoke, MirBody, type_name,
)
from tpy_mir import Return as Leave
from tpy_thir import (
    NUMBERS, BigInt, Block, Bool, Borrow, Break, Bytes, Call, Check, ClassId, ClassType, Continue,
    Convert, Copy, Count, ExprStmt, Field, ForEach, FuncId, FunctionDecl, Global, If, Index,
    Literal, Local, LocalDecl, LocalKind, Logic, LogicOp, Move, Op, Operation, Place, Pointee,
    Read, Ref, Return, Stmt, Store, Str, Type, Typing, Unit, Value, While, known_step,
    operands, target_of,
)

from .errors import NotAnalyzed
from .refers import variable

Operand = Read | Move | Literal
# The types of values that refer to nothing. An `int`, a text or bytes may be looked at where
# another variable holds it, which is what `storage` and `saves` tell.
VALUES = (*NUMBERS, Bool, Str, Bytes)


@dataclass
class _Open:
    """A block that is being written. `end` None: something still follows, or nobody
    gets here."""
    statements: list[Store] = field(default_factory=list)
    end: End | None = None


def plain_classes(index: Index) -> Set[ClassId]:
    """The classes whose objects every pass has rules for: their fields refer to nothing. They
    hold values, or objects of such a class."""
    found: set[ClassId] = set()
    for c in index.inner_first:
        if index.is_plain(c) and all(
                isinstance(f.type, VALUES) or isinstance(f.type, ClassType) and f.type.id in found
                for f in index.classes[c].known_fields):
            found.add(c)
    return found


def blocks(index: Index, fn: FunctionDecl, plain: Set[ClassId], refused: Mapping[FuncId, str],
           gaps: Gathered) -> MirBody | None:
    """The body of `fn` as blocks. None: it has something that no pass knows, all of which
    `gaps` has then. `plain`: `plain_classes`. `refused`: the functions that cannot be called
    yet, and why."""
    return _Blocks(index, fn, plain, refused, gaps).run()


class _Blocks:
    """Writes the blocks of one function.

      `open`: all blocks so far. `here`: the number of the one that is being written.
      `failed`: that of the one an error leads to, once there is any.
      `loops`: for each loop around it where a `continue` and where a `break` goes on.
      `temps`: the variables for what an operand gives, and those that loops count in.
      `made`: the variables that have been given an object.
    """

    def __init__(self, index: Index, fn: FunctionDecl, plain: Set[ClassId],
                 refused: Mapping[FuncId, str], gaps: Gathered) -> None:
        self.fn, self.plain, self.refused, self.gaps = fn, plain, refused, gaps
        self.typing = Typing(index, fn)
        self.loops: list[tuple[int, int]] = []
        self.temps: dict[str, LocalDecl] = {}
        self.made: set[str] = set()
        self.open = [_Open()]
        self.here = 0
        self.error = Local(self.unused("_e"))
        self.failed: int | None = None

    def run(self) -> MirBody | None:
        name = self.fn.id.name
        with self.gaps.within(self.fn):
            if self.fn.body is None:
                raise NotAnalyzed(f"{name}, which has no body,")
            for t in (*(p.type for p in self.fn.params), *(v.type for v in self.fn.locals)):
                if not self.has_rules(t):
                    raise NotAnalyzed(f"the type {type_name(t)}")
        self.body(self.fn.statements)
        if self.fn.id in self.gaps.functions:
            return None
        if self.open[self.here].end is None and self.reached()[self.here]:
            if not isinstance(self.fn.result, Unit):
                last = self.fn.statements[-1] if self.fn.statements else None
                with self.gaps.within(self.fn):
                    raise NotAnalyzed(f"{name}, which may end without a result,", last)
                return None
            self.end(Leave())
        return self.finished()

    def finished(self) -> MirBody:
        """The blocks that something leads to, the failing one last."""
        reached = self.reached()
        order = [k for k in range(len(self.open)) if reached[k] and k != self.failed]
        if self.failed is not None and reached[self.failed]:
            order.append(self.failed)
        new = {k: n for n, k in enumerate(order)}
        out = []
        for k in order:
            end = self.open[k].end
            assert end is not None
            out.append(BasicBlock(tuple(self.open[k].statements), _renamed(end, new)))
        # The error is not among the locals: no type says "any error" yet.
        return MirBody(self.fn.id, (*self.fn.locals, *self.temps.values()), tuple(out))

    def reached(self) -> list[bool]:
        found = [False] * len(self.open)
        todo = [0]
        while todo:
            k = todo.pop()
            if not found[k]:
                found[k] = True
                end = self.open[k].end
                todo += leads_to(end) if end is not None else ()
        return found

    # ---------------------------------------------------------------- blocks

    def new(self) -> int:
        self.open.append(_Open())
        return len(self.open) - 1

    def end(self, end: End) -> None:
        """Ends the block that is written. What follows without a `here` of its own is
        never reached."""
        self.open[self.here].end = end
        self.here = self.new()

    def go(self, block: int) -> None:
        self.end(Goto(block))

    def failing(self) -> int:
        """The block that an error leads to."""
        if self.failed is None:
            self.failed = self.new()
            self.open[self.failed].end = Fail(self.error)
        return self.failed

    def unused(self, name: str) -> str:
        while name in self.typing.locals:
            name = f"_{name}"
        return name

    def temp(self, v: Value) -> Local:
        t = self.typing.value(v)
        assert t is not None
        return self.variable(f"_t{v.number}", t)

    def variable(self, name: str, t: Type) -> Local:
        name = self.unused(name)
        self.temps[name] = LocalDecl(name, t, LocalKind.HIDDEN)
        return Local(name)

    # ------------------------------------------------------------ statements

    def body(self, statements: Iterable[Stmt]) -> None:
        for s in statements:
            with self.gaps.within(self.fn, s):
                self.statement(s)

    def statement(self, s: Stmt) -> None:
        if isinstance(s, Store):
            self.stored(s)
            v = self.operand(s.value)
            place = self.place(s.place, s)
            self.open[self.here].statements.append(Store(place, v, number=s.number))
        elif isinstance(s, ExprStmt):
            self.operand(s.value, unit=True)
        elif isinstance(s, Return):
            value = self.operand(s.value, unit=True) if s.value is not None else None
            self.end(Leave(value, number=s.number))
        elif isinstance(s, If):
            then, orelse, after = self.new(), self.new(), self.new()
            self.condition(s, then, orelse)
            for block, body in ((then, s.then), (orelse, s.orelse)):
                self.here = block
                self.body(body)
                self.go(after)
            self.here = after
        elif isinstance(s, While):
            head, inside, after = self.new(), self.new(), self.new()
            self.go(head)
            self.here = head
            self.condition(s, inside, after)
            self.here = inside
            self.round(s.body, head, after)
            self.go(head)
            self.here = after
        elif isinstance(s, ForEach) and isinstance(s.source, Count):
            self.count(s, s.source)
        elif isinstance(s, (Break, Continue)):
            again, after = self.loops[-1]
            self.end(Goto(after if isinstance(s, Break) else again, number=s.number))
        else:
            raise NotAnalyzed(s)

    def stored(self, s: Store) -> None:
        """An object stays the one it is as long as its variable is there: only in a field another
        one takes its place."""
        name, t = variable(s.place), self.typing.place(s.place)
        if isinstance(t, (Ref, ClassType)) and name in {p.name for p in self.fn.params}:
            raise NotAnalyzed(f"an assignment to the parameter {name}")
        if isinstance(t, ClassType) and not isinstance(s.place, Field):
            if not isinstance(name, str) or name in self.made:
                raise NotAnalyzed("an object in the place of another one")
            self.made.add(name)

    def round(self, body: Iterable[Stmt], again: int, after: int) -> None:
        self.loops.append((again, after))
        self.body(body)
        self.loops.pop()

    def count(self, s: ForEach, c: Count) -> None:
        """A loop over numbers, always with a counter of its own: whether the variable can be
        it is an answer for the outputs."""
        t = self.typing.locals[s.local.name]
        start, stop, step = (self.bound(s, v) for v in (c.start, c.stop, c.step))
        counter, goes_by = Read(self.variable(f"_n{s.number}", t)), known_step(c)
        inside, after = self.new(), self.new()
        if goes_by is None:
            counts = self.new()
            self.compare(s, "zero", Operation.EQ, step, Literal(0, t), self.failing(), counts)
            self.here = counts
        self.open[self.here].statements.append(Store(counter.place, start, number=s.number))
        head, again = self.new(), self.new()
        self.go(head)
        self.here = head
        if goes_by is None:
            up, down = self.new(), self.new()
            self.compare(s, "up", Operation.GT, step, Literal(0, t), up, down)
            self.here = up
            self.compare(s, "less", Operation.LT, counter, stop, inside, after)
            self.here = down
            self.compare(s, "more", Operation.GT, counter, stop, inside, after)
        else:
            self.compare(s, "more" if goes_by < 0 else "less",
                         Operation.GT if goes_by < 0 else Operation.LT, counter, stop, inside,
                         after)
        self.here = inside
        self.open[inside].statements.append(Store(s.local, counter, number=s.number))
        self.round(s.body, again, after)
        self.go(again)
        self.here = again
        if goes_by in (1, -1) or isinstance(t, BigInt):
            # It stops at a number of the type, or the type has every number.
            self.simple(counter.place, Op(Operation.ADD, (counter, step), frozenset(), t))
            self.go(head)
        else:
            # A next number that does not fit the type lies behind the stop, which does. Nobody
            # reads this error, so it is kept apart from those that leave the function.
            past = Local(self.unused(f"_past{s.number}"))
            count = Op(Operation.ADD, (counter, step), frozenset({Check.OVERFLOW}), t)
            self.end(Invoke(counter.place, count, head, thrown=Catch(past, after)))
        self.here = after

    def bound(self, s: ForEach, v: Value) -> Operand:
        """The body is written even where this is refused, as after a condition."""
        with self.gaps.within(self.fn, s):
            return self.operand(v)
        return Literal(0, self.typing.locals[s.local.name])

    def compare(self, s: ForEach, name: str, op: Operation, a: Operand, b: Operand, then: int,
                orelse: int) -> None:
        """Goes on by a comparison that the source does not write out."""
        into = self.variable(f"_{name}{s.number}", Bool())
        self.simple(into, Op(op, (a, b), frozenset(), Bool()))
        self.end(Branch(Read(into), then, orelse, number=s.number))

    def condition(self, s: If | While, then: int, orelse: int) -> None:
        """The blocks of the bodies are written even where the condition is refused, so
        that what is wrong in them is told in the same run."""
        with self.gaps.within(self.fn, s):
            self.branch(s.cond, then, orelse, s.number)

    def branch(self, v: Value, then: int, orelse: int, number: int | None) -> None:
        """Goes on in one of two blocks. The right side of an `and` or `or` runs only
        where the left one does not decide."""
        if isinstance(v, Logic):
            right = self.new()
            if v.op is LogicOp.AND:
                self.branch(v.a, right, orelse, number)
            else:
                self.branch(v.a, then, right, number)
            self.here = right
            self.branch(v.b, then, orelse, number)
        elif isinstance(v, Op) and v.op is Operation.NOT:
            self.branch(v.args[0], orelse, then, number)
        elif isinstance(v, Block):
            self.body(v.body)
            self.branch(v.value, then, orelse, number)
        elif isinstance(v, Literal):
            self.go(then if v.value else orelse)
        else:
            self.end(Branch(self.operand(v), then, orelse, number=number))

    # ---------------------------------------------------------------- values

    def has_rules(self, t: Type) -> bool:
        """Whether every pass knows what to do with a value of the type."""
        of = target_of(t)
        return isinstance(t, VALUES) or isinstance(of, ClassType) and of.id in self.plain

    def place(self, p: Place, at: Value | Store) -> Place:
        """The place once the value it is found by has run."""
        if isinstance(p, (Local, Global)):
            return p
        if isinstance(p, Field):
            return replace(p, place=self.place(p.place, at))
        if isinstance(p, Pointee):
            return replace(p, value=self.operand(p.value))
        raise NotAnalyzed(p, at)

    def operand(self, v: Value, unit: bool = False) -> Operand:
        """What is left of `v` once it has run: a constant, or a variable that nothing
        else changes. `unit`: `None` has a rule here."""
        t = self.typing.value(v)
        assert t is not None
        if not (self.has_rules(t) or unit and isinstance(t, Unit)):
            raise NotAnalyzed(f"a value of the type {type_name(t)}", v)
        if isinstance(v, Literal):
            return v
        if isinstance(v, (Read, Borrow, Move)):
            # What runs later may change the variable: this is its value now.
            return self.keep(v, replace(v, place=self.place(v.place, v)))
        if isinstance(v, Copy):
            return self.keep(v, replace(v, value=self.operand(v.value)))
        if isinstance(v, Block):
            self.body(v.body)
            return self.operand(v.value, unit)
        if isinstance(v, Logic):
            into, after = self.temp(v), self.new()
            ways = self.new(), self.new()
            self.branch(v, *ways, None)
            for block, holds in zip(ways, (True, False)):
                self.here = block
                self.open[block].statements.append(
                    Store(into, Literal(holds, Bool()), number=v.number))
                self.go(after)
            self.here = after
            return Read(into)
        if isinstance(v, (Op, Convert, Call)):
            return self.run_one(v)
        raise NotAnalyzed(v)

    def keep(self, v: Value, what: Value) -> Operand:
        """`what`: `v` with operands that have run."""
        into = self.temp(v)
        self.open[self.here].statements.append(Store(into, what, number=v.number))
        return self.kept(into)

    def kept(self, into: Local) -> Operand:
        """An object goes on to whoever takes it, anything else is read."""
        t = self.typing.locals.get(into.name) or self.temps[into.name].type
        return Move(into) if isinstance(t, ClassType) else Read(into)

    def run_one(self, v: Op | Convert | Call) -> Operand:
        if isinstance(v, Op) and Check.RANGE in v.checks:
            raise NotAnalyzed(f"the operator {SIGNS[v.op]}", v)
        if isinstance(v, Call) and v.target.func in self.refused:
            func = v.target.func
            raise NotAnalyzed(f"a call of {func.name}, {self.refused[func]},", v)
        ready = {a.number: self.operand(a) for a in operands(v)}
        what: Op | Convert | Call
        if isinstance(v, Convert):
            what = replace(v, value=ready[v.value.number])
        else:
            what = replace(v, args=tuple(ready[a.number] for a in v.args))
        if isinstance(what, Call):
            what = replace(what, order=None)
        into = self.temp(v) if not isinstance(v.type, Unit) else None
        self.simple(into, what)
        return self.kept(into) if into is not None else Literal(None, Unit())

    def simple(self, into: Place | None, what: Op | Convert | Call) -> None:
        """One operation, conversion or call whose operands have run."""
        if (isinstance(what, Call) or isinstance(what, Op) and what.checks
                or isinstance(what, Convert) and what.checked):
            ok = self.new()
            self.end(Invoke(into, what, ok, thrown=Catch(self.error, self.failing())))
            self.here = ok
        else:
            assert into is not None
            self.open[self.here].statements.append(Store(into, what))


def leads_to(end: End) -> tuple[int, ...]:
    """The blocks that may run next."""
    if isinstance(end, Goto):
        return (end.block,)
    if isinstance(end, Branch):
        return end.then, end.orelse
    if isinstance(end, Invoke):
        return (end.ok,) if end.thrown is None else (end.ok, end.thrown.block)
    return ()


def _renamed(end: End, new: dict[int, int]) -> End:
    if isinstance(end, Goto):
        return Goto(new[end.block], number=end.number)
    if isinstance(end, Branch):
        return Branch(end.cond, new[end.then], new[end.orelse], number=end.number)
    if isinstance(end, Invoke):
        thrown = end.thrown
        return replace(end, ok=new[end.ok], thrown=thrown and replace(
            thrown, block=new[thrown.block]))
    return end
