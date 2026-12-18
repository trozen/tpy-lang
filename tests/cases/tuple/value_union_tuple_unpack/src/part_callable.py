# A callable element unpacks by value like a scalar one, whatever types its
# signature names: a list parameter is no object the callable holds.
from typing import Callable

from tpy import int32


def pop(xs: list[int32]) -> int32:
    return xs.pop()


def callable_elem() -> None:
    pairs: list[tuple[Callable[[list[int32]], int32], int32]] = []
    pairs.append((pop, 9))
    cb, n = pairs[0]  # tpyc: ok
    values: list[int32] = [3]
    print("callable_elem", cb(values), n, len(values))


# a loop head over a nested tuple holding such a callable binds it the same
def nested_head(pairs: list[tuple[tuple[Callable[[list[int32]], int32], int32], int32]]) -> None:
    for pair, n in pairs:  # tpyc: ok
        cb, k = pair
        values: list[int32] = [3]
        print("nested_head", cb(values), k, n)


def main() -> None:
    callable_elem()
    pairs: list[tuple[tuple[Callable[[list[int32]], int32], int32], int32]] = []
    pairs.append(((pop, 3), 9))
    nested_head(pairs)
