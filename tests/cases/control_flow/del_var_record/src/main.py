# del on record type locals, an Optional one that may hold None included
from dataclasses import dataclass

from tpy import nocopy, readonly

@dataclass
class Point:
    x: int
    y: int

def main() -> None:
    p = Point(1, 2)
    print(p.x)
    del p
    p = Point(3, 4)
    print(p.x)
    one_arm(True)
    one_arm(False)
    rebound_none(True)
    rebound_none(False)
    readonly_rebound(True)
    readonly_rebound(False)


# An Optional bound on one arm may still hold None at the `del`: it only
# unbinds the name (BUGS.md#del-readonly-holder-unbind-only).
def one_arm(c: bool) -> None:
    q: Point | None = None
    if c:
        q = Point(5, 6)
    del q  # tpyc: ok
    print("one_arm", c)


# Rebound to None on one path: the same (BUGS.md#del-readonly-holder-unbind-only).
def rebound_none(c: bool) -> None:
    q: Point | None = Point(7, 8)
    if c:
        q = None
    del q  # tpyc: ok
    print("rebound_none", c)


@nocopy
class N:
    def __init__(self, v: int) -> None:
        self.v = v


# A readonly local never gives the object it holds away, rebound fresh or
# not: `del` only unbinds the name, and the object dies at the end of the
# scope.
def readonly_rebound(c: bool) -> None:
    p: readonly[N] = N(1)
    if c:
        p = N(2)
    print("readonly_rebound", p.v)
    del p  # tpyc: ok
    q: readonly[N] | None = N(3)
    if c:
        q = N(4)
    if q is not None:
        print("readonly_opt_rebound", q.v)
    del q  # tpyc: ok


main()
