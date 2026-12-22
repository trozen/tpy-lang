# A generic generator's `with` target lives in the frame: at a @nomove value
# type `__enter__()`'s value moves there, as its concrete twin's ("Movability").
from typing import Iterator
from tpy import int32, Own, nomove, ValueType


@nomove
class V(ValueType):
    def __init__(self, n: int32 = 0) -> None:
        self.n = n


class BoxMgr[T]:
    def __init__(self, v: Own[T]) -> None:
        self.val = v

    def __enter__(self) -> T:
        return self.val

    def __exit__(self, et, ev, tb) -> None:
        pass


def with_lent[T](m: BoxMgr[T]) -> Iterator[int32]:
    with m as v:  # tpyc: error(/cannot move a V into 'v' here: at .with_lent.V.. .called at main.py:31., V is not movable/)
        yield 1


def main() -> None:
    bm = BoxMgr[V](V(3))
    for x in with_lent(bm):
        print(x)


main()
