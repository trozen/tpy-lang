# A generic `T | None` local is a pointer at a class `T`, so a storage
# Optional that dies with its statement (an `Own[T] | None` result) has no
# storage for it to point into: refused at the declaration.
from tpy import Own


class C:
    def __init__(self, n: int) -> None:
        self.n = n


def own_opt[T](x: T) -> Own[T] | None:
    return x


def held[T](x: T) -> bool:
    p: T | None = own_opt(x)  # tpyc: error(/borrow_source/)
    return p is not None


def main() -> None:
    print(held(C(1)))


main()
