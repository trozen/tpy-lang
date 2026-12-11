# `alias.v` reads a non-Final variable `alias` only imports by name: refused
# (LANGUAGE_FEATURES "Default parameter and field values").
from tpy import int32
import alias


def f(x: int32 = alias.v) -> int32:  # tpyc: error(/Default parameter value reads 'alias.v', which is not Final/)
    return x


def main() -> None:
    print(f())


main()
