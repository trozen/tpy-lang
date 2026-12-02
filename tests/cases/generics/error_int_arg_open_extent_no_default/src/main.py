# A class without `__init__` constructs with no arguments only when every
# field does: in a generic body the open extent N holds its NoDefault
# element, so Outer[N]() is refused there.
from tpy import Array, int32


class NoDefault:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class Outer[N: int]:
    a: Array[NoDefault, N]


class Runner[N: int]:
    def run(self) -> None:
        Outer[N]()  # tpyc: error(/cannot be constructed without arguments/)


def main() -> None:
    Runner[2]().run()


main()
