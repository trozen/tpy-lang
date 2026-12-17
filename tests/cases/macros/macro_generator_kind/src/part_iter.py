# A class macro's `__iter__` built without `is_method`, yielding through `self`, is a
# method iterated as a generator, beside its hand-written twin.
from typing import Iterator
from tpy import int32
from genmac import add_yield_iter


@add_yield_iter
class Counter:  # tpyc: ok
    def __init__(self, n: int32) -> None:
        self.n = n


class CounterTwin:
    def __init__(self, n: int32) -> None:
        self.n = n

    def __iter__(self) -> Iterator[int32]:
        yield self.n
        yield self.n + 1


def main() -> None:
    c = Counter(4)
    print("iter_macro_yield", [x for x in c])
    # Mutated after the frame is made: the generator reads `self` per pull.
    it = iter(c)
    c.n = 8
    print("iter_macro_yield_alias", list(it))
    t = CounterTwin(4)
    print("iter_twin_yield", [x for x in t])
    it2 = iter(t)
    t.n = 8
    print("iter_twin_yield_alias", list(it2))
