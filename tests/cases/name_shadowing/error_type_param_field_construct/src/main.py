# A field default `T()` of the class's type parameter reads the type
# parameter, which no default may (CPython calls the TypeVar and raises).
from tpy import int32


class Box[T]:
    y: T = T()  # tpyc: error(/'T' is a type parameter of 'Box' here; a default must be a module-level Final constant/)


def main() -> None:
    print(Box[int32]().y)


main()
