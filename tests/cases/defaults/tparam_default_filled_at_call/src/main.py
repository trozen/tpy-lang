# An omitted `T()` default is filled at the call as the written `Cell()` and
# passed as it is; a constructor keeps `T()` in its C++ signature.
from typing import Iterator

from tpy import Own, int32

from fixtures import Bumps, Cell
import part_frames
import part_bindings


def bump_default[T: Bumps](c: T = T()) -> int32:
    return c.bump()


# The body only calls a method on 'c', so the owned argument is dropped at
# the return, unconsumed, as the warning says.
def own_default[T: Bumps](c: Own[T] = T()) -> int32:  # tpyc: warning(/Own\[T\] param 'c' is never consumed/)
    return c.bump()


def kw_after[T: Bumps](c: T = T(), k: int32 = 5) -> int32:
    return c.bump() + k


def pick[T](c: T = T()) -> T:
    return c


def gen[T: Bumps](c: T = T()) -> Iterator[int32]:
    yield c.bump()
    yield c.bump()


class Keep[T]:
    def __init__(self, x: T = T()) -> None:
        self.v = x  # tpyc: warning(/may copy T into field/)


def main() -> None:
    # function: each omitted argument is a fresh object, lent for the call
    print("function", bump_default[Cell](), bump_default[Cell]())  # tpyc: ok
    # Own[T]: the filled object moves in
    print("own", own_default[Cell]())  # tpyc: ok
    # keyword past the default: the gap before `k` is filled
    print("keyword", kw_after[Cell](k=3))  # tpyc: ok
    # generator: the frame keeps a seated object, across every resume
    g = gen[Cell]()  # tpyc: ok
    print("generator", next(g, -1), next(g, -1))
    print("generator loop", [v for v in gen[Cell]()])
    # returned reference: the result points into the filled temporary
    r = pick[Cell]()  # tpyc: warning(/default argument 'c'; the default argument is a temporary/)
    # constructor: the default stays in the C++ signature
    # (BUGS.md#ctor-type-param-default-not-filled-at-call)
    k = Keep[Cell]()  # tpyc: ok
    k.v.bump()
    print("constructor", k.v.n)
    part_frames.main()
    part_bindings.main()


main()
