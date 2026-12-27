# Storing a union that may hold an object that cannot be copied, and is read
# later, is refused as storing the object is.
from tpy import int32, nocopy


@nocopy
class N:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k


class Holder:
    u: N | int32

    def __init__(self) -> None:
        self.u = 1


def fill(d: Holder, u: N | int32) -> None:
    d.u = u  # tpyc: error(/N \| int32/)


def main() -> None:
    d = Holder()
    fill(d, 2)


main()
