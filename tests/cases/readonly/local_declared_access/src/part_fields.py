# A readonly Optional field in either spelling meets a readonly local or
# parameter as one type (no name writes its payload: reads are the check).
from typing import Optional

from tpy import Own, int32, readonly

from fixtures import A


class H:
    x: Optional[readonly[A]]
    v: Optional[readonly[int32]]
    t: tuple[readonly[A], int32]

    def __init__(self, a: Own[A], b: Own[A]) -> None:
        self.x = a
        self.v = 4
        self.t = (b, 1)


def show(p: readonly[A] | None) -> int32:
    return p.n if p is not None else -1


def show_v(p: Optional[readonly[int32]]) -> int32:
    return p if p is not None else -1


def ro_receiver(h: readonly[H]) -> None:
    # readonly receiver: each field read binds its readonly local spelling.
    p: readonly[A] | None = h.x  # tpyc: ok
    q: Optional[readonly[int32]] = h.v  # tpyc: ok
    y: readonly[tuple[A, int32]] = h.t  # tpyc: ok
    print("field_ro", show(p), q if q is not None else -1, y[0].n, y[1])
    # the parameter twins of the same reads.
    print("field_ro_param", show(h.x), show_v(h.v))  # tpyc: ok


def mut_receiver(h: H) -> None:
    # mutable receiver: the field's own readonly payload, same spellings.
    p: readonly[A] | None = h.x  # tpyc: ok
    q: Optional[readonly[int32]] = h.v  # tpyc: ok
    y: readonly[tuple[A, int32]] = h.t  # tpyc: ok
    h.v = 5
    print("field_mut", show(p), q if q is not None else -1, y[0].n,
          show(h.x), show_v(h.v))


def none_seeded(ro: readonly[A], c: bool) -> None:
    # a None-seeded local takes the readonly value; it meets a readonly
    # parameter and a readonly local.
    x = None
    if c:
        x = ro
    q: readonly[A] | None = x  # tpyc: ok
    print("none_seeded", show(x), show(q))  # tpyc: ok


def main() -> None:
    h = H(A(3), A(6))
    ro_receiver(h)
    mut_receiver(h)
    ro = A(2)
    none_seeded(ro, True)
    none_seeded(ro, False)
