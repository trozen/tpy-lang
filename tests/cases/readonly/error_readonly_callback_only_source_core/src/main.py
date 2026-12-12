# A type parameter a callable's `readonly[P]` parameter alone binds is the
# core `P` (the callable takes a plain `P` too), so the kept callable does
# not take a readonly argument; `keep[readonly[P]](read)` or a
# `Callable[[readonly[P]], int32]` annotation binds `T = readonly[P]`.
# A designed restriction: docs/READONLY_DESIGN.md "`@readonly` decorator (shorthand)".
from typing import Callable
from tpy import int32, readonly
import part_lever


class P:
    def __init__(self, w: int32) -> None:
        self.w = w


def read(p: readonly[P]) -> int32:
    return p.w


def keep[T](f: Callable[[T], int32]) -> Callable[[T], int32]:
    return f


def go(q: readonly[P]) -> int32:
    k = keep(read)
    return k(q)  # tpyc: error(/Cannot pass readonly\[P\] as mutable P/)


def main() -> None:
    print(go(P(5)), part_lever.go(part_lever.P(6)))


main()
