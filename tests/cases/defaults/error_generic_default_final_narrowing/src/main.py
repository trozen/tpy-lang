# A generic slot's Final default is checked at each instantiation: 5000000000
# is no int32.
from typing import Final
from tpy import int64

K: Final[int64] = 5000000000


def gk[T](x: T, y: T = K) -> T:
    return y


def main() -> None:
    print(gk(1))  # tpyc: error(/Default value for 'y' is incompatible with type 'int32'/)


main()
