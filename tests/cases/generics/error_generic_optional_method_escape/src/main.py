# A generic `T | None` method result of a local holder returned at a class T
# would dangle (docs/LANGUAGE_FEATURES.md "Pointer Constructors").
from tpy import int32


class C:
    def __init__(self, n: int32) -> None:
        self.n = n


class H[T]:
    def __init__(self, x: T) -> None:
        self.x = x

    def get(self) -> T | None:
        return self.x


def escape() -> C | None:
    h = H[C](C(12))
    return h.get()  # tpyc: error(/would dangle/)


def main() -> None:
    p = escape()
    if p is not None:
        print(p.n)


main()
