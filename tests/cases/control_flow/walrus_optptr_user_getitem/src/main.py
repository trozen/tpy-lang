# A pointer-Optional walrus over a user `__getitem__` binds the pointer the
# dunder lends (an element of `items`), as the declaration `r = b[0]` does.
from tpy import int32


class Rec:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class Bag:
    items: list[Rec]

    def __init__(self) -> None:
        self.items = [Rec(1)]

    def __getitem__(self, i: int32) -> Rec | None:
        if i < len(self.items):
            return self.items[i]
        return None


def f(b: Bag) -> int32:
    if (r := b[0]) is not None:  # tpyc: ok
        return r.n
    return 0


def bump(b: Bag) -> None:
    # A write through the target reaches the element the dunder lends.
    if (r := b[0]) is not None:  # tpyc: ok
        r.n += 10


def main() -> None:
    print(f(Bag()))
    b = Bag()
    bump(b)
    print("bump", b.items[0].n)


main()
