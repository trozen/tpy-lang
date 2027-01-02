"""What the analysis finds out about each function, for every output: where a
variable lives, what is saved, when an object is destroyed. The answers belong to
the THIR function and are keyed by its numbers or by the names of its variables;
the body as blocks, on which they are worked out, is in `blocks`."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from enum import Enum
from typing import TypeVar

from tpy_thir import AnyPath, Change, Effects, Failure, Path

K = TypeVar("K")
V = TypeVar("V")


class MissingAnswer(LookupError):
    """The error for a question that nobody has answered: an entry of a `Table` was
    read that no pass has put there.

      `table`: the name of the table.
      `key`: what was asked for.
    """
    def __init__(self, table: str, key: object) -> None:
        super().__init__(f"no answer in {table} for {key}")
        self.table = table
        self.key = key


class Table(Mapping[K, V]):
    """The answers to one question, by the thing asked about, as `slots["p"]`.

    It is filled by one pass, each key once. "Nothing" is an entry, too: a key
    without one was never answered, and reading it is a `MissingAnswer`.
    """
    def __init__(self, name: str, rows: Mapping[K, V] | None = None) -> None:
        self.name = name
        self._rows: dict[K, V] = dict(rows or {})

    def put(self, key: K, value: V) -> None:
        if key in self._rows:
            raise ValueError(f"{self.name}: {key} is answered twice")
        self._rows[key] = value

    def __getitem__(self, key: K) -> V:
        try:
            return self._rows[key]
        except KeyError:
            raise MissingAnswer(self.name, key) from None

    # `Mapping` asks by reading, which would raise MissingAnswer.
    def __contains__(self, key: object) -> bool:
        return key in self._rows

    def __iter__(self) -> Iterator[K]:
        return iter(self._rows)

    def __len__(self) -> int:
        return len(self._rows)

    def __repr__(self) -> str:
        return f"Table({self.name!r}, {self._rows!r})"


class BodyPart(Enum):
    """The part that a list of statements is of what holds it: an `If` has a `THEN` and
    an `ELSE`, everything else only a `BODY`.
    """
    BODY = "body"
    THEN = "then"
    ELSE = "else"


@dataclass(frozen=True)
class BodyId:
    """The name of a `Body`, a list of statements in a THIR function: `#5.body` is the
    body of the loop that has the number 5, and `body` that of the function.

      `number`: that of the statement or value it is a part of, None for the function.
      `part`: which part of it.
    """
    number: int | None = None
    part: BodyPart = BodyPart.BODY


class Holds(Enum):
    """The state of a variable just before something happens to it. In a loop, `p = P(i)`
    finds it empty in the first round and full in the next, so `MAYBE`.

      `EMPTY`: nothing.
      `FULL`: something.
      `MAYBE`: the one or the other, by the way the body went.
    """
    EMPTY = "empty"
    FULL = "full"
    MAYBE = "maybe"


class Keep(Enum):
    """The way an operand is kept that is worked out before its turn: `OWN` for the `r.name`
    in `show(r.name, rename(r))`, since `rename` changes that text.

      `VALUE`: a number, by value.
      `VIEW`: a text, bytes or a big int, as a view of the one that is there.
      `OWN`: a text, bytes or a big int, as a copy of its own.
      `TAKEN`: the same, but taken out of a new object without a name, which needs it no more.
      `REF`: an object, by a reference to it.
      `OBJECT`: a new object, itself; also where the operand is a reference that lends it.
    """
    VALUE = "value"
    VIEW = "view"
    OWN = "own"
    TAKEN = "taken"
    REF = "ref"
    OBJECT = "object"


class Storage(Enum):
    """The way a variable holds a text, bytes or a big int. The `n` of `for n in names` is a view
    as long as nothing changes `names` meanwhile.

      `VIEW`: it looks at one that somebody else holds.
      `OWN`: it has a copy of its own.
    """
    VIEW = "view"
    OWN = "own"


class Counter(Enum):
    """The place where a loop over numbers counts. `for i in range(n)` can count in `i`
    itself, unless its body assigns `i`.

      `SAME`: in the variable of the loop itself.
      `SEPARATE`: in one of its own.
    """
    SAME = "same"
    SEPARATE = "separate"


@dataclass(frozen=True)
class Slot:
    """The place of a variable in the function, or of an object without a name that is needed
    longer than its statement: the statements it is declared among, and its turn there.
    The `n` of `for n in names` is the first in the body of the loop.

      `body`: the statements it is declared in, at whose end it ends,
          unless it is `static`.
      `position`: its number among what is declared there. Objects end in the reverse
          order.
      `at`: the first statement among them that names it, or the value after those of a
          block: it is declared there. For the variable of a loop, the loop itself. For an
          object, the first of them that makes it or that names what refers to it.
      `starts`: that is a store, and gives it its first value. For an object, it is made
          there.
      `optional`: it starts empty.
      `static`: it lives as long as the program.
    """
    body: BodyId
    position: int
    at: int
    starts: bool = False
    optional: bool = False
    static: bool = False

    @property
    def in_loop_head(self) -> bool:
        """It is the variable of a loop and lives in the body of that loop."""
        return self.body == BodyId(self.at)


@dataclass(frozen=True)
class Saves:
    """The operands of one statement or value that are worked out before the rest, each
    into a variable of its own: `r.name` in `f(r.name, rename(r))`, since `rename`
    changes it. Nothing reads that variable but the operand, once, also in the text of a
    native function. So whatever takes a saved operand over takes the variable, in every
    output.

      `operands`: pairs (number of the operand, how it is kept), in the order they
          run.
      `in_body`: the variables stand in the body around it, not inside it.
    """
    operands: tuple[tuple[int, Keep], ...] = ()
    in_body: bool = False


@dataclass(frozen=True)
class Warn:
    """A warning for the user.

      `line`: the source line it is about.
    """
    line: int
    text: str


AnyPlace = Path | AnyPath


@dataclass(frozen=True)
class WhileWalking:
    """A danger that a function has for its callers: it changes one thing while it walks
    another. `extend(a, b)` adds to `a` while it goes over `b`, which is wrong when a
    caller gives one object for both.

      `walked`: what it goes over.
      `changed`: what it changes meanwhile.
      `line`: the source line where it changes it, if there is one.
    """
    walked: AnyPlace
    changed: AnyPlace
    line: int | None


# Of a function that is known to do nothing a caller would notice.
NO_EFFECTS = Effects(known=True, fails=frozenset())


@dataclass(frozen=True)
class Summary:
    """What a call of one function with a body does, in words for people: no pass and no output
    reads it. For `rename(r)` it says that `r.name` gets another value.

      `effects`: the same that the library declares for a function without a body.
      `lines`: triples (part, how, source line): where in the body a change of
          `effects` happens. One that has no line is not here.
      `runs`: pairs (parameter or type parameter, method): it calls the method on it.
      `while_walking`: what it changes while it walks something.
    """
    effects: Effects = NO_EFFECTS
    lines: frozenset[tuple[AnyPlace, Change, int]] = frozenset()
    runs: frozenset[tuple[str, str]] = frozenset()
    while_walking: frozenset[WhileWalking] = frozenset()

    def __post_init__(self) -> None:
        if not {(p, how) for p, how, _ in self.lines} <= self.effects.writes:
            raise ValueError("a line is given for a change that is not among the effects")


@dataclass(frozen=True)
class MirResult:
    """The answers for one function, all that an output needs beside its THIR. There is a
    table for each question, below as "what is asked about -> the answer".

      `slots`: a local -> where it lives.
      `fills`: a store -> the local whose slot the object goes into.
      `means`: a read, move, borrow, store or clear -> the local whose slot it is about;
          None: known only at run time.
      `holds`: a store, loop or clear -> what the slot holds just before.
      `drops`: a body, or a statement that leaves one or refills a slot -> the
          locals that end there, in this order.
      `saves`: a statement or value -> the operands that run before the rest of it.
      `storage`: a parameter or local of a text, bytes or big int type -> a view, or a copy of
          its own.
      `counter`: a loop over numbers -> what it counts in.
      `moves`: a value that something may take over -> whether it may. These are the operands
          that the result of a native function may take over: the function declares it
          (`adopts`), and the value has something to take over; and what a store or `return` gives,
          or a loop over numbers counts by, where that is a read of a type that is expensive to
          copy, unless the store is to a variable that only looks at it. Yes: it has just been made,
          or the read hands over what the variable or field has. It is about the read or value
          itself, so for one that is saved it is no: whatever takes it takes the variable that it is
          saved in (`Saves`).
          Each of these has an answer. A read that none of them asks about has none, and is
          not moved. One of a part of an object without a name may be moved by the target by
          itself, where it is lent to a native function: that is wrong if something runs at the
          end of the object, and nobody notices it otherwise.
      `fails`: a value -> how it can fail.
      `leading`: in a constructor, the stores that initialize its fields; None in
          any other function.
      `warnings`: what the user is to be told.
    """
    slots: Table[str, Slot] = field(default_factory=lambda: Table("slots"))
    fills: Table[int, str] = field(default_factory=lambda: Table("fills"))
    means: Table[int, str | None] = field(default_factory=lambda: Table("means"))
    holds: Table[int, Holds] = field(default_factory=lambda: Table("holds"))
    drops: Table[int | BodyId, tuple[str, ...]] = field(default_factory=lambda: Table("drops"))
    saves: Table[int, Saves] = field(default_factory=lambda: Table("saves"))
    storage: Table[str, Storage] = field(default_factory=lambda: Table("storage"))
    counter: Table[int, Counter] = field(default_factory=lambda: Table("counter"))
    moves: Table[int, bool] = field(default_factory=lambda: Table("moves"))
    fails: Table[int, frozenset[str | Failure]] = field(default_factory=lambda: Table("fails"))
    leading: tuple[int, ...] | None = None
    warnings: tuple[Warn, ...] = ()
