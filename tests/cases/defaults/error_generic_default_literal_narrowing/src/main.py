# A generic slot's literal default is checked at each instantiation: 200 is
# no int8.
from tpy import int8


def f[T](a: T, x: T = 200) -> T:
    return x


def main() -> None:
    print(f(int8(1)))  # tpyc: error(/Default value for 'x' is incompatible with type 'int8'/)


main()
