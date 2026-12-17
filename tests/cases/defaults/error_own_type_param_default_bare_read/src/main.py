# A bare read of the def's own type parameter in a default is refused, even
# where a module-level Final of that name exists (CPython reads the Final;
# BUGS.md#default-names-own-type-param-refused).
from typing import Final
from tpy import int32

N: Final[int32] = 3


def f[N](a: N, x: int32 = N) -> int32:  # tpyc: error(/A default may not use the name `N` of this function's type parameter \(TPy cannot tell it from the outer `N`\); rename one of them/)
    return x


def main() -> None:
    print(f(1))


main()
