# A match capture of a readonly Optional into a local a sibling arm declares
# mutable is refused; the remedy is a fresh name.
from tpy import int32, readonly


class A:
    def __init__(self, n: int32) -> None:
        self.n = n


def f(ro: readonly[A], c: bool) -> None:
    src = None
    if c:
        src = ro
    if c:
        match src:
            case p:  # tpyc: error(/Cannot pass readonly\[A \| None\] as mutable A \| None in variable 'p' -- bind a fresh name or drop the annotation/)
                pass
    else:
        p: A | None = None
    if p is not None:
        p.n = 99
    print(p is None)


f(A(1), True)
