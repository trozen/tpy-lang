# An `ArrayList` is copied with its elements, so the bound asks for them.
from tpy import Copyable, int32, nocopy
from tplib.array_list import ArrayList


@nocopy
class N:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k


def need[T: Copyable](x: T) -> int32:
    return 1


def main() -> None:
    a: ArrayList[N, 2] = ArrayList()
    print(need(a))  # tpyc: error(/'ArrayList\[N, 2\]' does not satisfy bound 'Copyable'/)


main()
