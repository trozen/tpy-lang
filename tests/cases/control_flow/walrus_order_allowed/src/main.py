# A walrus target read where its order against the store is fixed is accepted,
# with CPython's result, at every position (docs/LANGUAGE_FEATURES.md "Walrus order").
from typing import Iterator

from tpy import int32

import part_async
import part_ordered


def f(x: int32) -> int32:
    return x + 1


class CM:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v

    def __enter__(self) -> int32:
        return self.v

    def __exit__(self, et, ev, tb) -> None:
        pass


def free_function() -> None:
    xs = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]
    # `and`: the right operand runs after the left one's store.
    if (n := len(xs)) > 10 and n < 20:  # tpyc: ok
        print("and:", n)
    lines = ["a", "b", "q", "c"]
    i = 0
    # `and` in a `while` head.
    while (line := lines[i]) and line != "q":  # tpyc: ok
        print("while:", line)
        i += 1
    # A comprehension filter stores, the element reads.
    print("comp:", [y for x in xs if (y := f(x)) > 10])  # tpyc: ok
    # A conditional's arm reads what its test stored.
    r = m * 2 if (m := f(4)) > 3 else 0  # tpyc: ok
    print("ternary:", r)
    # Each `with` item runs after the one before it.
    with CM((y := 1)) as a, CM(y + 1) as b:  # tpyc: ok
        print("with:", a, b)
    # A later comparator reads what an earlier one stored.
    print("chain:", 0 < (z := 5) < z + 1)  # tpyc: ok
    # The next statement reads what the `assert` test stored.
    assert (k := f(1)) > 0, "positive"  # tpyc: ok
    print("assert:", k)
    # A walrus alone in an argument, and its value read by its own operator.
    print("arg:", (p := 5))  # tpyc: ok
    q = (w := 3) + 1  # tpyc: ok
    print("expr:", p, q, w)
    # The walrus's value runs before its store.
    c = 1
    c2 = (c := c + 1) * 10  # tpyc: ok
    print("value:", c, c2)


class Counter:
    n: int32

    def __init__(self) -> None:
        self.n = 0

    def bump(self) -> int32:
        # Method: `or` orders the read after the store.
        if (d := self.n + 1) > 5 or d == 1:  # tpyc: ok
            self.n = d
        return self.n


def gen(xs: list[int32]) -> Iterator[int32]:
    for x in xs:
        # Generator: the yielded conditional reads its test's walrus.
        yield h if (h := x * 2) > 2 else -1  # tpyc: ok


# Module level: a conditional's arm reads its test's walrus.
top = g * 2 if (g := f(9)) > 0 else 0  # tpyc: ok
print("module:", top, g)


def main() -> None:
    free_function()
    print("method:", Counter().bump())
    print("generator:", list(gen([1, 2, 3])))
    part_async.main()
    part_ordered.main()


main()
