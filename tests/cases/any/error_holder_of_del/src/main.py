# `Any` copies the object it is given, which a class holding one with
# `__del__` does not allow.
from typing import Any
from tpy import int32


class Closes:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k

    def __del__(self) -> None:
        print("close", self.k)


class Holder:
    c: Closes

    def __init__(self, k: int32) -> None:
        self.c = Closes(k)


def main() -> None:
    h = Holder(1)
    a: Any = h  # tpyc: error(/cannot store move-only type .*Holder/)
    print(a is not None, h.c.k)


main()
