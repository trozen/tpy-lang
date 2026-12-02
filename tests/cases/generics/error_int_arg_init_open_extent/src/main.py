# An `__init__` that leaves a field unset default-constructs it, so at an
# open extent the element must have a default constructor: Box[N] leaves
# Array[NoDefault, N] unset, refused as the written-out Array[NoDefault, 2]
# is (docs/LANGUAGE_FEATURES.md "Default construction is one fact").
from tpy import Array, int32


class NoDefault:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class Box[N: int]:
    a: Array[NoDefault, N]

    def __init__(self) -> None:  # tpyc: error(/field 'a' of type 'Array\[NoDefault, N\]' has no default constructor/)
        pass


def main() -> None:
    print(Box[2]().a[0].n)


main()
