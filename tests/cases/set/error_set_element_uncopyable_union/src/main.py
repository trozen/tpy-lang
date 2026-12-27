# A set element is copied into the table, which a holder of a union with an
# object that cannot be copied does not allow.
from tpy import int32, nocopy


@nocopy
class N:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k


class Key:
    u: N | int32

    def __init__(self, k: int32) -> None:
        self.u = k

    def __hash__(self) -> int32:
        return 1

    def __eq__(self, other: "Key") -> bool:
        return True


def main() -> None:
    ks = {Key(1)}  # tpyc: error(/'Key' is non-copyable and cannot be used as a set element/)
    print(len(ks))


main()
