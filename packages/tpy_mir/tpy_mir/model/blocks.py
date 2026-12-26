"""The body of a function as MIR has it: blocks, each ending in the one thing that
decides what runs next. `return 0 if w < 0 else w * h` is

    bb0:  _t0 = lt(read w, 0)
          branch read _t0 ? bb1 : bb2
    bb1:  return 0
    bb2:  invoke _t1 = mul[overflow](read w, read h), ok -> bb3, thrown _e -> bb4
    bb3:  return read _t1
    bb4:  fail _e

Its types, places, values and `Store` are those of THIR.
Inside a value, and where a place goes through a reference, stands only a `Read`,
a `Move` or a `Literal`; everything else has a statement of its own. What the analysis
finds out about the function is in `results`."""

from __future__ import annotations

from dataclasses import dataclass, field

from tpy_thir import (
    Call, ClassType, Clear, Convert, Copy, FuncId, Literal, Local, LocalDecl, Move, Op, Place, Read,
    Store,
)

Operand = Read | Move | Literal


@dataclass(frozen=True)
class Drop:
    """A step that destroys the object in a place: what happens to `p` at the end of the
    statements it lives in. The source has no word for it.

      `number`: that of the THIR node it comes from, None when it comes from none;
          no part of equality.
    """
    place: Place
    number: int | None = field(default=None, compare=False, kw_only=True)


Statement = Store | Clear | Drop


@dataclass(frozen=True)
class End:
    """The end of a block: the one thing in it that says what runs next, or that the
    function is left. This is the base of all kinds of ends. They name a block by its
    position in the body, so 2 is `bb2`.

      `number`: that of the THIR node it comes from, None when it comes from none;
          no part of equality.
    """
    number: int | None = field(default=None, compare=False, kw_only=True)


@dataclass(frozen=True)
class Goto(End):
    """The end of a block after which always the same block runs: `goto bb2`, as from the
    end of a loop's body back to its condition.

      `block`: which one.
    """
    block: int


@dataclass(frozen=True)
class Branch(End):
    """The end of a block that chooses between two by a bool: `branch read c ? bb1 : bb2`,
    what an `if` or the condition of a `while` becomes.

      `then`: the block for True.
      `orelse`: the block for False.
    """
    cond: Operand
    then: int
    orelse: int


@dataclass(frozen=True)
class Switch(End):
    """The end of a block that chooses among several by a value: `switch read x: 1 -> bb2,
    default -> bb4`, what a `match` becomes. The value is a number, or a member of an
    enum or of a union.

      `cases`: pairs (number or member, block).
      `default`: the block for everything else. None: the cases cover everything.
    """
    value: Operand
    cases: tuple[tuple[int | str, int], ...]
    default: int | None = None


@dataclass(frozen=True)
class SwitchClass(End):
    """The end of a block that chooses by the class of an error: `switch class _e: KeyError
    -> bb3, default -> bb4`, what the `except` lines of a `try` become.

      `error`: the local that holds the error.
      `cases`: pairs (class, block). The first counts that is the class of the error
          or a base of it.
      `default`: the block for all others.
    """
    error: Local
    cases: tuple[tuple[ClassType, int], ...]
    default: int


@dataclass(frozen=True)
class Return(End):
    """The end of a block that leaves the function normally: `return read x`.

      `value`: what it returns, None for nothing.
    """
    value: Operand | None = None


@dataclass(frozen=True)
class Fail(End):
    """The end of a block that leaves the function with an error: `fail _e`. No `except` in
    this function takes it, so the caller gets it.

      `error`: the local that holds the error.
    """
    error: Local


@dataclass(frozen=True)
class Catch:
    """The way out of an `Invoke` that failed: `thrown _e -> bb5`. It is no end itself but
    a part of one.

      `error`: the local that holds the error from then on.
      `block`: the block that runs next.
    """
    error: Local
    block: int


@dataclass(frozen=True)
class Invoke(End):
    """The end of a block that runs one thing that may fail and goes on by how it went:
    `invoke _t = call f(read x), ok -> bb3, thrown _e -> bb5`. What cannot fail is a
    `Store` in the middle of a block.

      `into`: where the result goes, None: it is not stored. On an error nothing
          is written there.
      `what`: a call, an operation or a conversion with a check, or a `Copy`, where a
          class in it has a `__copy__` that can fail.
      `ok`: the block that runs next when it did not fail.
      `returned`: where it goes on with an error that was returned, None: there is
          none of that kind.
      `thrown`: the same for an error that was thrown.
    """
    into: Place | None
    what: Call | Op | Convert | Copy
    ok: int
    returned: Catch | None = None
    thrown: Catch | None = None


@dataclass(frozen=True)
class Suspend(End):
    """The end of a block that stops a generator at a `yield`: `suspend read x, resumed ->
    bb4, abandoned -> bb6`. The caller gets the value, and may do anything before the
    body goes on.

      `resumed`: the block that runs when the caller asks for more.
      `abandoned`: the block that runs when the caller gives the body up here.
    """
    value: Operand
    resumed: int
    abandoned: int


@dataclass(frozen=True)
class BasicBlock:
    """A block, `bb1` in the text: a straight piece of a body. Its statements run one after
    another, and nothing jumps into or out of their middle; `end` says what is next."""
    statements: tuple[Statement, ...]
    end: End


@dataclass(frozen=True)
class MirBody:
    """The body of one function as blocks: the form in which lifetimes are worked out,
    and from which native code is made.

      `function`: the THIR function it is the body of.
      `locals`: its variables, those that only MIR needs included, such as `_t1`.
      `blocks`: named by their position. Number 0 is where the body starts.
    """
    function: FuncId
    locals: tuple[LocalDecl, ...]
    blocks: tuple[BasicBlock, ...]
