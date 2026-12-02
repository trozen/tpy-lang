# A name this module imports and then binds again with a `type` statement:
# an annotation after it means the module's own alias, as in CPython.
from __future__ import annotations

from tpy import int32

from part_item import Item

type Item = str

# an assignment alias reaching a later alias through an earlier `type`
# statement: only its own body is evaluated at once
type Chain = list[Last]
Head = int32 | Chain
type Last = str


def echo(x: Item) -> str:
    return x


def width(h: Head) -> int32:
    if isinstance(h, list):
        return len(h)
    return 0


def main() -> None:
    print("rebind:", echo("hi"))  # tpyc: ok
    names: Chain = ["p", "q"]
    print("rebind chain:", width(names))  # tpyc: ok
