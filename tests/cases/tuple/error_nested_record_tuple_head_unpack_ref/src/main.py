# A loop-head unpack whose target is a nested tuple holding a record is
# refused also where the target would refer to the step's element (an `int`
# beside the record): its element reads would take a borrow form the stored
# tuple is not (BUGS.md#nested-tuple-elem-member-bind-rejects).
class Box:
    def __init__(self, v: int) -> None:
        self.v = v


def bump(ts: list[tuple[tuple[int, Box], int]]) -> None:
    for a, n in ts:  # tpyc: error(/not yet supported/)
        a[1].v += n
    print("bump", ts[0][0][1].v)


def main() -> None:
    bump([((1, Box(2)), 3)])


main()
