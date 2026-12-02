# A nullable tuple holding an element by value (here a `str`), first bound
# inside a block, is refused: the element lives in the local, which an outer
# view would outlive (BUGS.md#block-nullable-tuple-value-element-refused).
from tpy import StrView, int32


class Box:
    n: int32
    s: str

    def __init__(self, n: int32, s: str) -> None:
        self.n = n
        self.s = s


def named(b: Box, none: bool) -> tuple[str, Box] | None:
    if none:
        return None
    return (b.s + "!", b)


def show(b: Box, flag: bool) -> None:
    keep: StrView = "init"
    if flag:
        t = named(b, False)  # tpyc: error(/decl\.branch_slot_type/)
        if t is not None:
            keep = t[0]
    print(keep)


show(Box(1, "hi"), True)
