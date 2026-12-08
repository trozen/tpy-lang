# A @readonly function used as a value (key=, map, a generic callback)
# keeps its signature as written, so `T` binds `P`.
from typing import Callable
from tpy import readonly, int32, Fn
from fixtures import P, Q, area


@readonly
def big(p: P) -> bool:
    return area(p) > 4


def apply[T](f: Callable[[T], int32], x: T) -> int32:
    return f(x)


def apply_fn[T](f: Fn[[T], int32], x: T) -> int32:
    return f(x)


@readonly
def height(p: P) -> int32:
    return p.h


def bump(p: P) -> int32:
    p.w += 1
    return p.w


def both[T](r: Callable[[T], int32], w: Callable[[T], int32], x: T) -> int32:
    return r(x) + w(x)


def main() -> None:
    ps = [P(3, 2), P(1, 1), P(2, 2)]
    m = min(ps, key=area)  # tpyc: ok
    # sorted / filter copy the elements, as with an undecorated callback
    s = sorted(ps, key=area)  # tpyc: warning(/copies P elements/)
    f = list(filter(big, ps))  # tpyc: warning(/copies P elements/)
    a = list(map(area, ps))  # tpyc: ok
    print("callback:", [q.w for q in s], a, len(f), f[0].w)
    # min hands back the caller's object: a write through it shows.
    m.w = 7
    print("callback:", ps[1].w)
    print("callback: apply", apply(area, ps[2]), apply_fn(area, ps[2]))  # tpyc: ok
    # a reader and a writer at one `T`: both bind `P`, the write shows
    b = both(height, bump, ps[0])  # tpyc: ok
    print("callback: both", b, ps[0].w)
    # a subclass argument: `T` binds `Q`, which the reader's `P` takes
    print("callback: subclass", apply(area, Q(2, 5)))  # tpyc: ok
