"""What running a piece of a body does, and when two pieces may not change places."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from tpy_thir import (
    AnyPath, Block, Break, Call, Change, Check, Continue, Convert, Count, Effects, ExprStmt,
    Failure, Float, ForEach, FuncId, FunctionDecl, Global, If, Index, Literal, Local, Logic, Node,
    Op, Path, Place, Program, Read, Return, Store, Typing, While, known_step,
)


@dataclass(frozen=True, slots=True)
class Does:
    """What a piece of a body does. For `G = n + 1` that is: it reads `n`, writes `G` and
    can fail with an overflow.

      `reads`, `writes`: a set of variables as the bits of one number, `Doing` says which
          bit is whose. So two large sets are joined or compared in one step.
      `output`: it writes something out.
      `fails`: how it can fail. A check of the compiler's own is there by its kind: each
          kind raises another class of error.
      `known`: it does nothing else. False: it calls a function that does not say what it
          does, which may read and write every variable of a module, print and fail.
    """
    reads: int = 0
    writes: int = 0
    output: bool = False
    fails: frozenset[str | Failure | Check] = frozenset()
    known: bool = True

    def __or__(self, other: Does) -> Does:
        return Does(self.reads | other.reads, self.writes | other.writes,
                    self.output or other.output, self.fails | other.fails,
                    self.known and other.known)


NOTHING = Does()
_OVERFLOW = Does(fails=frozenset({Check.OVERFLOW}))
_NOT_A_NUMBER = Does(fails=frozenset({"cannot convert float NaN to integer"}))
_STEP_IS_0 = Does(fails=frozenset({"range() arg 3 must not be zero"}))


class Doing:
    """Answers what any piece of one program does, and whether two may change places.

      `paths`: the variables of all modules; the one at `k` has the bit `1 << k`.
      `bits`: the same from the variable to its bit. Those of a function come after
          them, see `locals`.
      `globals`: all of these bits together.
      `calls`: what a call of each function does. Those of the library are here from the
          start, `summaries` adds the others.
      `refused`: the functions of the library for which that cannot be said yet, and why.
    """

    def __init__(self, program: Program, index: Index) -> None:
        self.index = index
        self.paths = [Path(g.place) for g in program.globals]
        self.bits: dict[Place, int] = {
            g.place: 1 << k for k, g in enumerate(program.globals)}
        self.globals = (1 << len(self.paths)) - 1
        self.calls: dict[FuncId, Does] = {}
        self.refused: dict[FuncId, str] = {}
        for f in program.functions:
            if f.native is not None:
                e = f.native.effects
                why = _refused(e)
                if why is not None:
                    self.refused[f.id] = why
                else:
                    self.calls[f.id] = Does(self._set(e.reads), self._set(p for p, _ in e.writes),
                                            e.output, e.fails, e.known)
        self._effects: dict[Does, Effects] = {}

    def _set(self, paths: Iterable[Path | AnyPath]) -> int:
        found = 0
        for p in paths:
            # What it reads of a parameter is the value that the call has given it.
            if isinstance(p, Path) and isinstance(p.root, Global):
                found |= self.bits[p.root]
        return found

    def locals(self, fn: FunctionDecl) -> dict[str, int]:
        """The bits of the variables of a function."""
        names = (*(p.name for p in fn.params), *(v.name for v in fn.locals))
        return {name: 1 << k for k, name in enumerate(names, len(self.paths))}

    def of_node(self, n: Node, locals: Mapping[str, int], typing: Typing) -> Does:
        """What a node itself does, without the parts it is made of. A variable of the
        function that is not among `locals` does not count."""
        if isinstance(n, (Read, Store)):
            p = n.place
            bit = locals.get(p.name, 0) if isinstance(p, Local) else self.bits[p]
            return Does(reads=bit) if isinstance(n, Read) else Does(writes=bit)
        if isinstance(n, ForEach) and isinstance(n.source, Count):
            return (Does(writes=locals.get(n.local.name, 0))
                    | (_STEP_IS_0 if known_step(n.source) is None else NOTHING))
        if isinstance(n, Op):
            return Does(fails=n.checks) if n.checks else NOTHING
        if isinstance(n, Convert):
            if not n.checked:
                return NOTHING
            of_float = isinstance(typing.value(n.value), Float)
            return _OVERFLOW | _NOT_A_NUMBER if of_float else _OVERFLOW
        if isinstance(n, Call):
            return self.calls[n.target.func]
        if isinstance(n, (Literal, Local, Global, Logic, Block, ExprStmt, If, While, Return, Break,
                          Continue)):
            return NOTHING
        raise TypeError(f"nothing says what this does: {n!r}")

    def conflict(self, a: Does, b: Does) -> bool:
        """Whether it can be noticed which of the two ran first. Of two overflows it can be,
        by the line of the error, and is no conflict: the language leaves that open."""
        writes, others = self._may_write(a), self._may_write(b)
        either = a.fails | b.fails
        return bool(writes & (b.reads | b.writes) or others & (a.reads | a.writes)
                    or (a.output or not a.known) and (b.output or not b.known)
                    # What is left behind is still there after an error.
                    or a.fails and (b.output or not b.known or others & self.globals)
                    or b.fails and (a.output or not a.known or writes & self.globals)
                    or a.fails and b.fails and (
                        len(either) > 1 or any(isinstance(f, Failure) for f in either)))

    def may_change(self, a: Does, b: Does) -> bool:
        """Whether `a` may write something that `b` reads. Of two calls that do not say what
        they do it may be something that is no variable of the program."""
        return (not a.known and not b.known
                or bool(self._may_write(a) & (b.reads if b.known else b.reads | self.globals)))

    def _may_write(self, d: Does) -> int:
        return d.writes if d.known else d.writes | self.globals

    def effects(self, d: Does) -> Effects:
        """The same as a caller sees it, who does not see the variables of the function."""
        found = self._effects.get(d)
        if found is None:
            found = self._effects[d] = Effects(
                d.known, frozenset(self._paths(d.reads)),
                frozenset((p, Change.REPLACES) for p in self._paths(d.writes)),
                output=d.output, fails=told(d.fails))
        return found

    def _paths(self, bits: int) -> list[Path]:
        return [p for p, bit in zip(self.paths, reversed(f"{bits:b}")) if bit == "1"]


def told(fails: frozenset[str | Failure | Check]) -> frozenset[str | Failure]:
    """The same in the words of the model, which has one for all checks."""
    return frozenset(Failure.CHECK if isinstance(f, Check) else f for f in fails)


def _refused(e: Effects) -> str | None:
    """What is declared here and has no place in a `Does`: nothing of it may be lost."""
    writes = [p for p, _ in e.writes]
    if any(not isinstance(p, Path) or p.steps for p in (*e.reads, *writes)):
        return "which reads or changes a part of an object"
    if any(isinstance(p, Path) and not isinstance(p.root, Global) for p in writes):
        return "which changes what it is given"
    if e.keeps or e.result_from:
        return "which keeps or lends an object"
    if any(how is not Change.REPLACES for _, how in e.writes):
        return "which adds or removes elements"
    return None
