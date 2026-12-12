# Regression: an operand whose type is a generic with an `N: int` param
# (Box[int32, 8]) must expose the int binding through TypeInfo.type_args as
# a plain int -- TypeInfo.from_tpy_type used to crash on it ("'int' object
# has no attribute 'is_value_type'"). A resolver macro reads the operand's
# analyzed type, so the local needs no annotation.
from intargmac import describe
from tpy import int32


class Box[T, N: int]:
    items: list[T]

    def __init__(self) -> None:
        self.items = []


def two_int32_8(b: Box[int32, 8]) -> str:
    return "2 args: int32, 8"


def other(b: Box[int32, 8]) -> str:
    return "other"


def main() -> None:
    b = Box[int32, 8]()
    print(describe(b))


main()
