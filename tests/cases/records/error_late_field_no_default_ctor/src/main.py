# A field assigned after another statement is built by its default constructor
# first, so a generic class with none at any `T` is refused as the class
# written out is.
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
        if b:
            self.h = Hold[T](5)
        self.h = Hold[T](6)  # tpyc: error(/non-default-constructible type 'Hold' must be initialized before/)


def main() -> None:
    print(Outer[int32](True).h.c.k)


main()
