# A declared read-only field bound into an `Optional[tuple]` local declared
# mutable is refused at the rebind: readonly projects onto the tuple's reference
# element (LANGUAGE_FEATURES "Readonly locals"). The readonly declaration the
# refusal names as a remedy stops in the lowering yet
# (BUGS.md#readonly-field-into-opt-borrow-tuple-rejects).
from tpy import int32, Own, readonly


class Box:
    val: int32

    def __init__(self, v: int32) -> None:
        self.val = v


class Holder:
    pair: tuple[int32, Box]

    def __init__(self, b: Box) -> None:
        self.pair = (1, b)


def read_only(h: readonly[Holder], flag: bool) -> int32:
    t: tuple[int32, Box] | None = None
    if flag:
        t = h.pair  # tpyc: error(/Cannot pass readonly\[Box\] as mutable Box in reassignment to 't' \(tuple element 1\)/)
    if t is not None:
        return t[1].val
    return -1


def main() -> None:
    h = Holder(Box(9))
    print(read_only(h, True))


main()
