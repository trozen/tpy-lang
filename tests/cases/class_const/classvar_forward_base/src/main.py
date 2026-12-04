# A ClassVar shadowing a base's is compared with it once both are typed,
# also when the base is declared after the class deriving from it and
# takes its type from its value.
from typing import ClassVar

from tpy import int32


class Sub(Mid):
    N: ClassVar = 20  # tpyc: ok
    M: ClassVar[int32] = 21  # tpyc: ok


class Mid:
    N: ClassVar = 10
    M: ClassVar = 11


def main() -> None:
    # Each class has its own slot: a write to Sub's leaves Mid's alone.
    Sub.N += 1
    print("forward base:", Mid.N, Sub.N, Mid.M, Sub.M)


main()
