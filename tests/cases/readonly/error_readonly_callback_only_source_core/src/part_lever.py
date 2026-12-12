# The lever: an explicit `readonly[P]` type argument binds `T = readonly[P]`,
# so the kept callable takes a readonly argument. Compiled before `main.py`
# stops; CPython cannot subscript a function, so no run pins it.
from typing import Callable
from tpy import int32, readonly


class P:
    def __init__(self, w: int32) -> None:
        self.w = w


def read(p: readonly[P]) -> int32:
    return p.w


def keep[T](f: Callable[[T], int32]) -> Callable[[T], int32]:
    return f


def go(q: readonly[P]) -> int32:
    k = keep[readonly[P]](read)
    return k(q)
