# A class with __del__ holding a custom-move Pool defined after it is
# movable through the Pool's __move__, as its reordered twin is.
from __future__ import annotations

from tpy import int32, uint32, Own, readonly
from tpy.mem import UninitArrayStorage


class Item:
    def __init__(self, name: str) -> None:
        self.name = name


class Wrapper:
    def __init__(self, p: Own["Pool[Item, 4]"]) -> None:
        self.p = p

    def __del__(self) -> None:
        pass


class Pool[T, N: int]:
    _storage: UninitArrayStorage[T, N]
    _size: uint32

    def __init__(self) -> None:
        self._storage = UninitArrayStorage[T, N]()
        self._size = 0

    def __del__(self) -> None:
        self._storage.drop_n(0, self._size)

    def __move__(self, other: Own[Pool[T, N]]) -> None:
        for ui in range(other._size):
            self._storage.init(ui, other._storage.take(ui))
        self._size = other._size

    def push(self, value: Own[T]) -> None:
        self._storage.init(self._size, value)
        self._size += 1

    @readonly
    def get(self, i: int32) -> readonly[T]:
        return self._storage.load(uint32.wrap(i))


def make() -> Own[Wrapper]:
    w = Wrapper(Pool[Item, 4]())
    w.p.push(Item("a"))
    return w  # tpyc: ok


def main() -> None:
    w = make()
    w.p.push(Item("b"))  # the moved-out pool keeps the element pushed in make()
    print("move:", w.p._size, w.p.get(0).name, w.p.get(1).name)
