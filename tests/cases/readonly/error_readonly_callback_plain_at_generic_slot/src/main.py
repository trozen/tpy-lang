# A callable whose parameter is plain `P` binds `T = P`, and a readonly
# argument cannot meet that `T`: the callable could write through it.
# A designed restriction: docs/READONLY_DESIGN.md "Core rules".
from tpy import Fn, int32, readonly


class P:
    def __init__(self, w: int32) -> None:
        self.w = w


def grow(p: P) -> int32:
    p.w += 1
    return p.w


def run_g[T](f: Fn[[T], int32], q: T) -> int32:
    return f(q)


def go(ro_q: readonly[P]) -> int32:
    return run_g(grow, ro_q)  # tpyc: error(/Cannot infer type arguments for 'run_g'/)


def main() -> None:
    print(go(P(5)))


main()
