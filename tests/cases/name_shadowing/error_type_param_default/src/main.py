# A constructor default naming the class's type parameter reads the type
# parameter, not the module's constant of that name, and no default may read
# it (CPython: the TypeVar; BUGS.md#int-type-param-default-refused).
from typing import Final
from tpy import int32

N: Final[int32] = 41


class Box[N: int]:
    k: int32

    def __init__(self, k: int32 = N) -> None:  # tpyc: error(/'N' is a type parameter of 'Box' here; a default must be a module-level Final constant/)
        self.k = k


def main() -> None:
    print(Box[3]().k)


main()
