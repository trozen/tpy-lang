# An open extent holds its element: in a generic body, Inline[NS, N] holds
# NS whatever N is, so it is not Send, as Array[NS, N] is not.
from tpy import Array, Ptr, int32, assert_send


class NS:
    def __init__(self, p: Ptr[int32]) -> None:
        self.p = p


class Inline[T, N: int]:
    items: Array[T, N]


class Outer[N: int]:
    def check(self) -> None:
        assert_send[Inline[NS, N]]()  # tpyc: error(/Inline\[NS, N\] is not Send/)


def main() -> None:
    Outer[2]().check()


main()
