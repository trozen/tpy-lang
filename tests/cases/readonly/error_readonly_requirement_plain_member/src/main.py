# A requirement spelled `readonly[Box]` hands the member a readonly argument:
# a member whose parameter is writable (no `readonly`, no `@readonly`) does
# not conform.
# A designed restriction: docs/READONLY_DESIGN.md "`@readonly` decorator (shorthand)".
from typing import Protocol
from tpy import readonly, int32


class Box:
    def __init__(self, n: int32) -> None:
        self.n = n


class Views(Protocol):
    def view(self, b: readonly[Box]) -> int32: ...


class Writer:
    def view(self, b: Box) -> int32:
        b.n += 1
        return b.n


def view_via(v: Views, b: readonly[Box]) -> int32:
    return v.view(b)


def main() -> None:
    print(view_via(Writer(), Box(3)))  # tpyc: error(/Type Writer does not conform to protocol Views/)


main()
