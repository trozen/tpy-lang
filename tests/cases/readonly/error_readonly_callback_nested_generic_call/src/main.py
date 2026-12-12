# A generic call nested in another's argument is typed before the outer
# call: `wrap_list(read)` has only the callback as a source for its `T`, so
# it binds the core `P`, and the outer call's readonly argument cannot raise
# it. The fix: an annotation (`part_lever.py`) or `wrap_list[readonly[P]]`.
# A designed restriction: docs/READONLY_DESIGN.md "`@readonly` decorator (shorthand)".
from typing import Callable
from tpy import Own, int32, readonly
import part_lever


class P:
    def __init__(self, w: int32) -> None:
        self.w = w


def read(p: readonly[P]) -> int32:
    return p.w


def wrap_list[T](f: Callable[[T], int32]) -> Own[list[Callable[[T], int32]]]:
    return [f]


def apply_first[T](cbs: list[Callable[[T], int32]], p: T) -> int32:
    return cbs[0](p)


def go(q: readonly[P]) -> int32:
    return apply_first(wrap_list(read), q)  # tpyc: error(/Cannot infer type arguments for 'apply_first'/)


def main() -> None:
    print(go(P(5)), part_lever.go(part_lever.P(6)))


main()
