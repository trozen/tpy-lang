# A str-element tuple Final as a parameter default is refused as the same
# value passed as the explicit argument is (call.arg_shape.tuple;
# BUGS.md#str-tuple-final-param-default-rejects).
from typing import Final
from tpy import int32

NAMES: Final[tuple[str, int32]] = ("n", 1)


def take(x: tuple[str, int32] = NAMES) -> int32:  # tpyc: error(/call.arg_shape.tuple/)
    return x[1]


def main() -> None:
    print(take())


main()
