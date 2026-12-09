# A generic slot's Final default with no folded value is refused at an
# instantiation narrower than the Final, as at the concrete slot.
from typing import Final
from tpy import int8, int32

K: Final[int32] = 50 * int32(4)


def f[T](a: T, x: T = K) -> T:
    return x


def main() -> None:
    print(f(int8(1)))  # tpyc: error(/Default value for 'x' is incompatible with type 'int8'/)


main()
