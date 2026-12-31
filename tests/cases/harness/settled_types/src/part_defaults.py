# Settled types at defaults and other rarer positions: a generic composite
# default (each element at its declared slot), a generic class field
# default, `cast`, a comprehension's result, an augmented subscript, and a
# quotient with no value.
from typing import cast
from tpy import int8, int64


def pair[T](y: T, x: tuple[T, int8] = (1, 2)) -> int8:  # tpyc: settled(1: T) settled(2: int8)
    return x[1]


class Cell[T]:
    a: T = 7  # tpyc: settled(7: T)


class Bag:
    d: dict[int8, int64]

    def __init__(self) -> None:
        self.d = {10: 1}

    def __getitem__(self, k: int8) -> int64:
        return self.d[k]

    def __setitem__(self, k: int8, v: int64) -> None:
        self.d[k] = v


def positions(n: int) -> None:
    print("d_pair", pair(int64(3)), Cell[int64]().a)
    # a cast's argument at a parameter takes the cast's type
    print("d_cast", cast(int64, 8))  # tpyc: settled(8: int64)
    # a comprehension's result fields at its element type
    ys: list[int64] = [i * 2 for i in range(3)]  # tpyc: settled(2: int32) settled(3: int32)
    bag = Bag()
    # the key enters the getter and the setter, the value the in-place add
    bag[10] += 11  # tpyc: settled(10: int8) settled(11: int64)
    print("d_aug", ys, bag[10])
    if n > 100:
        # a quotient with no value: its operands at the type the decider
        # resolved them (BUGS.md#int-pow-negative-exponent-panics)
        x8: int8 = 5 // 0  # tpyc: settled(5: int32) settled(0: int32)
        print(x8)


def main() -> None:
    positions(1)
