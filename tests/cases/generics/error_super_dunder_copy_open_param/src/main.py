# `super().__copy__()` of a bounded `__copy__` in generic code needs the bound
# there too.
from __future__ import annotations
from tpy import Own, int32
from tplib.array_list import ArrayList


class Stack[T](ArrayList[T, 4]):
    def dup(self) -> Own[ArrayList[T, 4]]:
        return super().__copy__()  # tpyc: error(/requires type parameter 'T' to satisfy 'Copyable'/)


def main() -> None:
    s = Stack[int32]()
    s.append(1)
    print(len(s.dup()))


main()
