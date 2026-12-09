# A generic class's field default must be of the formed type: "hi" is no
# int32.
from tpy import int32


class Box[T]:
    x: T = "hi"

    def __init__(self) -> None:
        pass


def main() -> None:
    print(Box[int32]().x)  # tpyc: error(/field 'x' of 'Box\[int32\]'/)


main()
