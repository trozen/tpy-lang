# A narrowed `Any` is a readonly view: handing it to a parameter not declared
# readonly[Q] is refused, even when the callee only reads
# (LANGUAGE_FEATURES.md "Any", `isinstance(x, T)` narrowing).
from typing import Any


class Q:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


def show(q: Q) -> int:
    return q.n


def free(v: Any) -> int:
    if isinstance(v, Q):
        return show(v)  # tpyc: error(/Cannot pass readonly\[Q\] as mutable Q/)
    return -1


def main() -> None:
    print(free(Q(1)))


main()
