# An integer type argument reaches a generic's field: Inline[NS, 2] holds
# Array[NS, 2], so it is not Send, and the chain names that field.
from tpy import Array, Ptr, int32, assert_send


class NS:
    def __init__(self, p: Ptr[int32]) -> None:
        self.p = p


class Inline[T, N: int]:
    items: Array[T, N]


# The chain walks through a second generic level, down to the Array field.
class Outer[T, N: int]:
    inner: Inline[T, N]


def main() -> None:
    assert_send[Outer[NS, 2]]()  # tpyc: error(/Outer\[NS, 2\] is not Send/)


main()
