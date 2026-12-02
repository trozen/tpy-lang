# A class without `__init__` constructs with no arguments only when every
# field does: Outer[2] holds Middle[2], whose Array[NoDefault, 2] does not.
from tpy import Array, int32


class NoDefault:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class Middle[N: int]:
    empty: Array[NoDefault, N]


class Outer[N: int]:
    m: Middle[N]


def main() -> None:
    Outer[2]()  # tpyc: error(/cannot be constructed without arguments/)


main()
