# A type parameter in an isinstance() test is no runtime class, whatever the
# module binds under its name (CPython: TypeError).
from tpy import int32

str = 3


def go[str](x: str) -> bool:
    return isinstance("hi", str)  # tpyc: error(/'str' is a type parameter here, not a runtime class/)


def main() -> None:
    print(go(1))


main()
