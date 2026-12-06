# A key callback over a readonly source takes each element at the source's
# access; over a mutable list the result is still the list's own element.
# Over a generator's copied steps a key that cannot write runs: one declared
# to take readonly[Q], or a nested def that only reads.
from typing import Callable, Iterator

from tpy import readonly


class Q:
    v: int

    def __init__(self, v: int) -> None:
        self.v = v


def ro_key(q: readonly[Q]) -> int:
    return q.v


def best_field(qs: readonly[list[Q]]) -> int:
    # The lambda's parameter is readonly[Q]: it reads a field.
    m = max(qs, key=lambda q: q.v)  # tpyc: ok
    return m.v


def best_named(qs: readonly[list[Q]]) -> int:
    # A key declaring readonly[Q] takes the readonly elements.
    m = min(qs, key=ro_key)  # tpyc: ok
    return m.v


def walk(qs: list[Q]) -> Iterator[Q]:
    for q in qs:
        yield q


def walk_ro(qs: list[Q]) -> Iterator[readonly[Q]]:
    for q in qs:
        yield q


def pick_declared(qs: list[Q], key: Callable[[readonly[Q]], int]) -> int:
    # The key's declared readonly parameter cannot write the step's copy.
    return min(walk_ro(qs), key=key).v  # tpyc: ok


def pick_nested(qs: list[Q]) -> int:
    def key(q: Q) -> int:
        return q.v
    # The nested def only reads its argument, as the lambda twin does.
    return max(walk(qs), key=key).v  # tpyc: ok


def main() -> None:
    qs = [Q(5), Q(20), Q(7)]
    print("ro key gen", pick_declared(qs, ro_key), pick_nested(qs))
    print("ro key field", best_field(qs), best_named(qs))
    # Over a mutable list the result is the element itself.
    m = max(qs, key=lambda q: q.v)  # tpyc: ok
    m.v += 1
    print("ro key mutable", qs[1].v)
