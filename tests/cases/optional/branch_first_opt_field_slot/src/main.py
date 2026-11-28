# A pointer-repr `Optional[T]` local FIRST bound inside a branch, from an
# optional FIELD read off a dying temporary: the whole optional is held in the
# write's own storage and the pointer lifts off it, as every rebind of the same
# source does (`opt_slot_field_rebind`). `part_branch`: the other compound
# statements, over a @nocopy payload (a copy fails the C++ build).
from tpy import int32, Own
import part_branch


class Point:
    tag: str

    def __init__(self, tag: str) -> None:
        self.tag = tag


class Holder:
    value: Point | None

    def __init__(self, x: int32) -> None:
        self.value = None
        if x > 0:
            self.value = Point("live")


def make_holder(x: int32) -> Own[Holder]:
    return Holder(x)


def branch_first(x: int32) -> str:
    if x > 1:
        # the subject: the name's FIRST binding, read after the statement
        p: Point | None = make_holder(x).value  # tpyc: ok
    else:
        p = None
    return "none" if p is None else p.tag


def main() -> None:
    print("branch first:", branch_first(0), branch_first(3))
    part_branch.main()


main()
