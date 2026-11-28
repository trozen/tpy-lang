# A value-typed parameter stored into a field moves only at its last use; a
# store the name is read after, or one inside a loop, keeps the copy.
from typing import Iterator


class Slot:
    v: int | None

    def __init__(self) -> None:
        self.v = None

    def take(self, opt: int | None) -> None:
        # method: the last use moves
        self.v = opt  # tpyc: ok
        print("method", self.v)


def store_last(a: Slot, opt: int | None) -> None:
    a.v = opt  # tpyc: ok -- last use of `opt`: moved into the field
    print("store_last", a.v)


def store_then_read(a: Slot, opt: int | None) -> None:
    a.v = opt  # tpyc: ok -- `opt` is read below: copied
    print("store_then_read", a.v, opt)


def store_in_loop(a: Slot, opt: int | None) -> None:
    for i in range(2):
        a.v = opt  # tpyc: ok -- the next pass reads `opt` again: copied
        print("store_in_loop", i, a.v)


def store_captured(a: Slot, opt: int | None) -> None:
    def show() -> None:
        print("store_captured", opt)
    a.v = opt  # tpyc: ok -- a closure reads `opt` later: copied
    show()


def store_finally(a: Slot, opt: int | None) -> None:
    try:
        a.v = opt  # tpyc: ok -- the finally reads `opt`: copied
    finally:
        print("store_finally", a.v, opt)


def store_gen(a: Slot, opt: int | None) -> Iterator[int]:
    yield 0
    a.v = opt  # tpyc: ok -- generator body, last use: moved
    yield 1


def main() -> None:
    big: int = 10**30
    store_last(Slot(), big)
    store_then_read(Slot(), big)
    store_in_loop(Slot(), big)
    store_captured(Slot(), big)
    store_finally(Slot(), big)
    Slot().take(big)
    g = Slot()
    print("store_gen", list(store_gen(g, big)), g.v)
