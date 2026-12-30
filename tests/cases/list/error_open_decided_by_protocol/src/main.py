# Only `int32` meets this protocol, so the call decides the number
# (docs/LANGUAGE_FEATURES.md "Parameters that leave the type open").
from typing import Protocol
from tpy import int32


class Adds(Protocol):
    def __add__(self, o: int32) -> int32: ...


def add(x: Adds) -> int32:
    return x.__add__(1)


def main() -> None:
    i = 1
    print(add(i))
    i = 5000000000  # tpyc: error(/'i' was used as int32 at line 17 \(an argument to 'add\(\)'\)/)
    print(i)


main()
