# A missed `Copyable` bound says which part cannot be copied.
from tpy import Copyable, int32, nocopy


@nocopy
class N:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k


class Holder:
    u: N | int32

    def __init__(self) -> None:
        self.u = 1


def need[T: Copyable](x: T) -> int32:
    return 1


def main() -> None:
    xs = [Holder()]
    print(need(xs))  # tpyc: error(/'list\[Holder\]' does not satisfy bound 'Copyable'/)


main()
