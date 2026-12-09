# A generic class's Final field default lands where the concrete type is
# formed: 200 is no int8.
from typing import Final
from tpy import int8, int32

K: Final[int32] = 200


class Box[T]:
    x: T = K

    def __init__(self) -> None:
        pass


def main() -> None:
    print(Box[int8]().x)  # tpyc: error(/field 'x' of 'Box\[int8\]' must be a constant its type holds/)


main()
