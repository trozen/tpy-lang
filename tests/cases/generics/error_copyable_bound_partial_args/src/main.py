# With some type arguments written, the missed bound is named as with none.
from tpy import Copyable, int32, nocopy


@nocopy
class N:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k


def need[R, T: Copyable](x: T, r: R) -> R:
    return r


def main() -> None:
    print(need[int32, _](N(1), 2))  # tpyc: error(/'N' does not satisfy bound 'Copyable' for type parameter 'T' of 'need'/)


main()
