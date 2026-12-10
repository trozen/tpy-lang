# A class bound twice: only the definition in effect (the last) decides the
# emitted member order; the earlier definition's constructor still compiles.
from tpy import int32


class C:
    a: int32
    b: int32

    def __init__(self) -> None:
        self.b = 1
        self.a = 2


# The rebinding assigns `a` first, the reverse of the first constructor.
class C:  # tpyc: ok
    a: int32
    b: int32

    def __init__(self) -> None:
        self.a = 1
        self.b = 2


def main() -> None:
    c = C()
    print("redefined", c.a, c.b)
    # The instance is shared, not copied: a write shows through the alias.
    d = c
    d.a = 5
    print("redefined", c.a, c.b)


main()
