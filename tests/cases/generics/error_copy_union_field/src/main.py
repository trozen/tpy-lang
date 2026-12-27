# A union field that may hold an object that cannot be copied stops the copy;
# the error names the field.
from tpy import copy, int32, nocopy


@nocopy
class N:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k


class Holder:
    u: N | int32

    def __init__(self) -> None:
        self.u = 1


def main() -> None:
    h = Holder()
    h2 = copy(h)  # tpyc: error(/'Holder' \(field 'u' has non-copyable type 'N \| int32'\)/)
    print(h2.u is not None)


main()
