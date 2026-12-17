# A macro adding a `yield` to `__init__` makes it a generator, refused as
# its hand-written twin is.
from tpy import int32
from gmac import add_yield


class C:
    a: int32

    @add_yield
    def __init__(self) -> None:  # tpyc: error(/'__init__' cannot be a generator method/)
        self.a = 1


def main() -> None:
    print(C().a)


main()
