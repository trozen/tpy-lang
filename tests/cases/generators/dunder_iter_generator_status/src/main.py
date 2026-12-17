# `__iter__` defs whose generator status is read off the def: a property named
# `__iter__`, a superseded class's non-yielding one, and a yielding one.
from typing import Iterator
from tpy import int32


class Bag:
    value: list[int32]

    def __init__(self, value: int32) -> None:
        self.value = [value]

    # A property named `__iter__` hands out the list's iterator.
    @property
    def __iter__(self) -> Iterator[int32]:  # tpyc: ok
        return iter(self.value)


vals = [9]


# A class defined twice: the superseded definition's `__iter__` and its
# default are never called.
class Twice:
    def __iter__(self, x: int32 = 1) -> Iterator[int32]:  # tpyc: ok
        return iter(vals)


class Twice:
    def m(self, x: int32 = 2) -> int32:
        return x


class Counter:
    def __init__(self, n: int32) -> None:
        self.n = n

    def __iter__(self) -> Iterator[int32]:
        yield self.n
        yield self.n + 1


def main() -> None:
    bag = Bag(7)
    # Mutated through the reference: the property's class is no copy.
    alias = bag
    alias.value.append(8)
    print("iter_property", bag.value[0], len(bag.value))
    print("iter_redefined_class", Twice().m())
    # The subject: a generator reads `self` per pull, so a write after
    # `iter()` shows.
    c = Counter(4)
    it = iter(c)
    c.n = 8
    print("iter_generator_alias", list(it))


main()
