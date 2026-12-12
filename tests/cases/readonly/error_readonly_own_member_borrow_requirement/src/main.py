# An `Own[...]` member parameter at a `readonly[...]` requirement is refused
# for now -- a current restriction, not the language rule; a direct call
# copies into the `Own` parameter with a warning
# (BUGS.md#own-member-param-meets-borrow-requirement).
from typing import Protocol
from tpy import readonly, int32, Own


class Box:
    def __init__(self, n: int32) -> None:
        self.n = n


class Views(Protocol):
    def view(self, b: readonly[Box]) -> int32: ...


class Taker:
    def view(self, b: Own[Box]) -> int32:
        return b.n


def view_via(v: Views, b: readonly[Box]) -> int32:
    return v.view(b)


def main() -> None:
    print(view_via(Taker(), Box(3)))  # tpyc: error(/Type Taker does not conform to protocol Views/)


main()
