# A `_` takes the value's access where it stands (an element spelled whole
# keeps its own); `readonly[_]` fills as its spelled twin.
from typing import Optional

from tpy import Own, Ptr, int32, readonly

from fixtures import A


class H:
    opt_ro: readonly[A] | None
    # The field spelling: an assignable field over a readonly payload.
    opt_ro2: Optional[readonly[A]]

    def __init__(self, a: Own[A], b: Own[A]) -> None:
        self.opt_ro = a
        self.opt_ro2 = b


def holes(ro: readonly[A], rl: readonly[list[A]], owner: list[A]) -> None:
    # `owner` is the list `rl` lends, holding `ro`.
    x: _ = ro  # tpyc: ok
    y: _ | None = ro  # tpyc: ok
    ys: list[_] = rl  # tpyc: ok
    owner[0].n += 1
    print("holes", x.n, y.n if y is not None else -1, len(ys))


def opt_holes(ro: readonly[A], h: H, c: bool, owner: A) -> None:
    # A readonly Optional value (`readonly[A] | None`, a None-seeded local and
    # a field) fills the hole readonly (`owner` is the object `ro` lends).
    p = None
    if c:
        p = ro
    x: _ = p  # tpyc: ok
    x2: _ | None = p  # tpyc: ok
    y: _ | None = h.opt_ro  # tpyc: ok
    y2: _ | None = h.opt_ro2  # tpyc: ok
    y3: _ = h.opt_ro2  # tpyc: ok
    owner.n += 10
    print("opt_holes", x.n if x is not None else -1,
          x2.n if x2 is not None else -1, y.n if y is not None else -1,
          y2.n if y2 is not None else -1, y3.n if y3 is not None else -1)


def tuple_holes(ro_t: readonly[tuple[A, A]], ro_n: readonly[tuple[A, int32]],
                owner: A) -> None:
    # a tuple's holes take the readonly at their own position (`owner` is
    # the object both tuples hold first).
    x: tuple[_, _] = ro_t  # tpyc: ok
    y: tuple[readonly[A], _] = ro_t  # tpyc: ok
    z: tuple[_, int32] = ro_n  # tpyc: ok
    # under `| None` the hole takes the readonly at its own position too.
    w: tuple[readonly[A], _] | None = ro_t  # tpyc: ok
    owner.n += 1
    print("tuple_holes", x[0].n, y[1].n, z[0].n, z[1],
          w[0].n if w is not None else -1)


def opt_value() -> None:
    # A readonly that protects nothing drops in both Optional spellings.
    p: Optional[readonly[int32]] = 2  # tpyc: ok
    q: readonly[int32] | None = 2  # tpyc: ok
    if p is not None:
        p += 1
    if q is not None:
        q += 1
    print("opt_value", p, q)


def main() -> None:
    xs = [A(1)]
    holes(xs[0], xs, xs)
    a = A(3)
    opt_holes(a, H(A(4), A(5)), True, a)
    opt_holes(a, H(A(4), A(5)), False, a)
    a.n = 3
    opt_value()
    tuple_holes((a, A(6)), (a, 7), a)
    # `readonly[_]` over a fresh list is `readonly[list[int32]]`.
    z: readonly[_] = [1, 2]  # tpyc: ok
    print("readonly_hole", len(z))
    # readonly protects nothing through a pointer: `readonly[Ptr[int32]]`
    # is `Ptr[int32]`, in both Optional spellings.
    p: Ptr[int32] = None
    w: readonly[_] | None = p  # tpyc: warning(/is redundant/)
    o: Optional[readonly[_]] = p  # tpyc: warning(/is redundant/)
    print("ptr_hole", w is None, o is None)
