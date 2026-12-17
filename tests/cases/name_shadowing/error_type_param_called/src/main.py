# A call of a type parameter's name calls no module function of that name:
# the type parameter binds it in the body (CPython: TypeError, a type
# parameter is not callable).
from tpy import int32


def T() -> int32:
    return 9


def go[T](x: T) -> int32:
    return T()  # tpyc: error(/'T' is a type parameter here, not a value/)


def main() -> None:
    print(go(1))


main()
