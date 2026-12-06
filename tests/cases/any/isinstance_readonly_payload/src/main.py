# An `Any` narrowed by isinstance is a readonly view of its payload: reads,
# @readonly methods and readonly[P] parameters take it at every position.
from typing import Any
from tpy import readonly


class Q:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    @readonly
    def get(self) -> int:
        return self.n


def look(q: readonly[Q]) -> int:
    return q.n


def free(v: Any) -> int:
    # free function: field read, @readonly method, readonly[Q] parameter
    if isinstance(v, Q):
        return v.n + v.get() + look(v)  # tpyc: ok
    return -1


class Holder:
    def method(self, v: Any) -> int:
        # method
        if isinstance(v, Q):
            return look(v)  # tpyc: ok
        return -1


def loop(xs: list[Any]) -> int:
    # loop binder over a list of Any
    t = 0
    for x in xs:
        if isinstance(x, Q):
            t += x.get()  # tpyc: ok
        elif isinstance(x, int):
            t += x
    return t


def compound(v: Any) -> int:
    # `and` operand reading through the condition-scoped cast
    if isinstance(v, Q) and v.get() > 0:  # tpyc: ok
        return look(v)
    return -1


def closure(v: Any) -> int:
    # closure
    def inner() -> int:
        if isinstance(v, Q):
            return v.get()  # tpyc: ok
        return -1
    return inner()


def main() -> None:
    print("free", free(Q(2)), free(1))
    print("method", Holder().method(Q(3)))
    print("loop", loop([Q(1), 3, Q(5)]))
    print("compound", compound(Q(4)), compound(Q(0)))
    print("closure", closure(Q(8)))


main()
