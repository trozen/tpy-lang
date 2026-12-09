# A constant default at a type parameter's optional slot is checked where a
# call binds the parameter: 300 is out of int8's range.
from typing import Final
from tpy import int8, int64

K: Final[int64] = 300


def f[T](a: T, x: T | None = K) -> bool:
    return x is None


def main() -> None:
    print(f(int8(1)))  # tpyc: error(/incompatible with type 'int8 \| None'/)


main()
