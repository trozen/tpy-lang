# A field assigned in a branch is built by its default constructor first. A
# generic class is refused there when something it holds, at any depth, has no
# default constructor whatever `T` is.
from __future__ import annotations
from tpy import int32


class Closes:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k

    def __del__(self) -> None:
        print("close", self.k)


class Hold[T]:
    c: Closes
    xs: list[T]

    def __init__(self, k: int32) -> None:
        self.c = Closes(k)
        self.xs = []


class Outer[T]:
    h: Hold[T]

    def __init__(self, b: bool) -> None:
        print("body")  # tpyc: error(/field 'h' of type 'Hold\[T\]' has no default constructor/)
        if b:
            self.h = Hold[T](5)
        else:
            self.h = Hold[T](5)


def main() -> None:
    print(Outer[int32](True).h.c.k)


main()
