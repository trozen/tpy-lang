# A child `__init__` that does not initialize its base needs the base to
# construct with no arguments: at an open extent Outer[N]'s
# Array[NoDefault, N] holds its element, so Child[N] is refused
# (docs/LANGUAGE_FEATURES.md "Default construction is one fact").
from tpy import Array, int32


class NoDefault:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def __del__(self) -> None:
        pass


class Outer[N: int]:
    a: Array[NoDefault, N]


class Child[N: int](Outer[N]):
    x: int32

    def __init__(self) -> None:  # tpyc: error(/does not initialize base 'Outer', but 'Outer' cannot be constructed without arguments/)
        self.x = 5


class Runner[N: int]:
    def run(self) -> None:
        print(Child[N]().x)


def main() -> None:
    Runner[2]().run()


main()
