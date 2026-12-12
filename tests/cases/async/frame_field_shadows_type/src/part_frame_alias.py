# A frame's holder is spelled qualified exactly where its bare spelling
# names a member of the frame: an imported alias the holder spells, yes; a
# type it never spells (the yielded `P` of a frame it holds), no.
from typing import Iterator
from tpy import int32, Own
from aliases import Num, Short


class P:
    x: int32

    def __init__(self, x: int32) -> None:
        self.x = x


class Pair[T, U]:
    def __enter__(self) -> bool:
        return True

    def __exit__(self, et: None, ev: None, tb: None) -> None:
        pass


def wrap[T](x: T) -> Own[Pair[T, Short]]:
    return Pair[T, Short]()


def fresh() -> Own[Pair[Num, Num]]:
    return Pair[Num, Num]()


item = P(2)


def inner() -> Iterator[P]:
    yield item


def phantom(P: bool, uint16_t: bool) -> Iterator[bool]:
    with wrap(inner()):  # tpyc: ok -- spells `Short`, not the hidden `P`
        yield P and uint16_t


def hidden_alias(Num: bool) -> Iterator[bool]:
    with fresh():  # tpyc: ok -- `Num` is a field: the alias is spelled out
        yield Num


def main() -> None:
    print("unspelled hidden type:", list(phantom(True, True)))
    print("hidden imported alias:", list(hidden_alias(True)))
