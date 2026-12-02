# An integer type argument reaches a generic's field: Inline[NS, 2] holds
# Array[NS, 2], so it is not Sync, and the chain names that field.
from tpy import Array, Ptr, int32, assert_sync


class NS:
    def __init__(self, p: Ptr[int32]) -> None:
        self.p = p


class Inline[T, N: int]:
    items: Array[T, N]


def main() -> None:
    assert_sync[Inline[NS, 2]]()  # tpyc: error(/Inline\[NS, 2\] is not Sync/)


main()
