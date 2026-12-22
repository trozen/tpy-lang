# A macro changes the program only through what it hands over while its callback
# runs; what it leaves untouched keeps its meaning. One example per macro kind.
from typing import Final

from tpy import int32
from cmac import attach, edit_kept, keep as keep_default, place
from dep import P
from kmac import classify, keep, poke, select, unit
import part_call
import part_class
import part_function
import part_moved
import part_placed

VAL: Final[int32] = 100
OTHER: Final[int32] = 50


@keep
def first() -> int32:
    n: int32 = 1
    n += 1
    return n


# `poke` edits the body `keep` kept of `first`.
@poke
def second() -> int32:
    return 3


@keep_default
class Late:
    x: int32 = 17


# `edit_kept` edits the default `keep_default` kept of `Late`.
@edit_kept
class Editor:
    pass


# dep.P's default placed untouched, with another name, and with `VAL` anew.
@attach
class Placed:
    kept: int32
    other: int32
    anew: int32


# dep.Cleared's default, dep's `VAL`, though no field of dep has it any more.
@place(source="Cleared")
class PlacedCleared:
    x: int32


def as_literal(x: int32, n: int32) -> str:
    return f"as_literal {x} {n}"


def as_call(x: int32, n: int32) -> str:
    return f"as_call {x} {n}"


def from_property(n: int32) -> str:
    return f"from_property {n}"


class Box:
    @property
    def p(self) -> int32:
        return 5


def main() -> None:
    print("function", first(), second())
    print("class late edit", Late().x)
    placed = Placed()
    print("class placed", P().x, placed.kept, placed.other, placed.anew,
          PlacedCleared().x)
    # A resolver reads its operands after expansion, before analysis: a property
    # read is still one, a macro call is what it expanded to.
    print("resolver property", select(Box().p))
    print("resolver operand", classify(unit(), 2), classify(6, 2))
    part_class.main()
    part_call.main()
    part_function.main()
    part_moved.main()
    part_placed.main()


main()
