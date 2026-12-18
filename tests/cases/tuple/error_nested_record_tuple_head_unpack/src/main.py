# A loop-head unpack whose target is a nested tuple holding a record is
# refused, as the plain unpack is: the target would copy the record where
# CPython's target refers to the list's own object
# (BUGS.md#nested-tuple-elem-member-bind-rejects).
from tpy import int32


class Box:
    def __init__(self, v: int32) -> None:
        self.v = v


def bump(ts: list[tuple[tuple[int32, Box], int32]]) -> None:
    for a, n in ts:  # tpyc: error(/not yet supported/)
        a[1].v += n
    print("bump", ts[0][0][1].v)


def main() -> None:
    bump([((1, Box(2)), 3)])


main()
