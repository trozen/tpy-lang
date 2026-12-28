# A repeat copies its element into every place, which a union that may hold an
# object that cannot be copied does not allow.
from tpy import Own, int32, nocopy


@nocopy
class N:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k


def twice(k: int32, small: bool) -> Own[list[N | int32]]:
    u: N | int32 = N(k)
    if small:
        u = 1
    return [u] * 2  # tpyc: error(/Cannot repeat an element of non-copyable type N \| int32/)


def main() -> None:
    print(len(twice(1, True)))


main()
