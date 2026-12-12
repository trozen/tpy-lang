# The lever: an annotation spelling `readonly[P]` types the inner call, so
# the outer call binds `T = readonly[P]`. Compiled before `main.py` stops.
from typing import Callable
from tpy import Own, int32, readonly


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
    cbs: list[Callable[[readonly[P]], int32]] = wrap_list(read)
    return apply_first(cbs, q)
