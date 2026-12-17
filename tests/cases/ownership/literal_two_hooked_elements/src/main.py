# A list literal of two new hooked records still copies each out of its
# initializer list (BUGS.md#list-literal-record-copy-hook-runs); one moves in.
from tpy import Own, int32


class C:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v

    def __copy__(self) -> Own["C"]:
        return C(self.v + 100)


def main() -> None:
    one = [C(1)]
    one.append(C(0))
    print("one", one[0].v)
    # The pinned divergence: each element's hook runs once (CPython runs none).
    two = [C(1), C(2)]
    two.append(C(0))
    print("two", two[0].v, two[1].v)


main()
