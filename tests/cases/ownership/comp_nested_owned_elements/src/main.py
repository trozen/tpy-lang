# An element a source gives up, read by an inner comprehension's loop: every
# step but the first would read a moved-out object, so each one copies.
from typing import Iterator
from tpy import error_return, int32, Own
import part_positions
from fixtures import P, ps, show


def eat(p: Own[P]) -> int32:  # tpyc: warning(/never consumed/)
    return len(p.xs)


def pairs() -> Iterator[Own[tuple[P, P]]]:
    yield (P(1), P(2))
    yield (P(3), P(4))


class Bag:
    def __iter__(self) -> Iterator[Own[P]]:
        yield P(5)
        yield P(6)


class Src:
    i: int32

    def __init__(self):
        self.i = 0

    def __iter__(self) -> "Src":
        return self

    @error_return(StopIteration)
    def __next__(self) -> Own[P]:
        if self.i >= 2:
            raise StopIteration
        self.i += 1
        return P(self.i)


def generator() -> None:
    show("list", [[p for _ in range(2)] for p in ps()])  # tpyc: warning(/copies P into owned storage/)
    show("filter", [[p for i in range(3) if i > 0] for p in ps()])  # tpyc: warning(/copies P into owned storage/)
    show("outer filter", [[p for _ in range(2)] for p in ps() if p.n > 1])  # tpyc: warning(/copies P into owned storage/)
    show("tuple head", [[a for _ in range(2)] for a, b in pairs()])  # tpyc: warning(/copies P into owned storage/)
    dicts = [{k: p for k in range(2)} for p in ps()]  # tpyc: warning(/copies P into owned storage/)
    print("dict value", [[len(p.xs) for p in d.values()] for d in dicts])
    sets = [{p for _ in range(2)} for p in ps()]  # tpyc: warning(/copies P into owned storage/)
    print("set", [[len(p.xs) for p in s] for s in sets])
    print("argument", [[eat(p) for _ in range(2)] for p in ps()])  # tpyc: warning(/copies P into owned storage/)
    print("receiver", [[p.finish() for _ in range(2)] for p in ps()])  # tpyc: warning(/copies P into owned storage/)


def classes() -> None:
    show("class", [[p for _ in range(2)] for p in Bag()])  # tpyc: warning(/copies P into owned storage/)
    show("own next", [[p for _ in range(2)] for p in Src()])  # tpyc: warning(/copies P into owned storage/)


def main() -> None:
    generator()
    classes()
    # One read per element still moves it.
    show("once", [[p] for p in ps()])  # tpyc: ok
    part_positions.main()


show("module", [[p for _ in range(2)] for p in ps()])  # tpyc: warning(/copies P into owned storage/)
main()
