# A field default reading a non-Final ClassVar through its class is refused,
# as a parameter default is.
from typing import ClassVar
from tpy import int32


class B:
    K: ClassVar[int32] = 4


class C:
    k: int32 = B.K  # tpyc: error(/'B.K' is a class variable/)

    def __init__(self) -> None:
        pass


def main() -> None:
    print(C().k)


main()
