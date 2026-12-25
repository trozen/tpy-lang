# The settled type sema records for each number literal at each slot it
# enters (TpyModule.settled_types), pinned by `# tpyc: settled(...)`: one
# section per position; the other positions live in the part modules.
from typing import Any, Final
from tpy import int8, int64, float32, copy
import part_compare
import part_positions
import part_stores
import part_fixes
import part_holes
import part_defaults
import part_lifecycle
import part_overload
import part_cast


class Box:
    # a class constant's tuple initializer
    PAIR: Final[tuple[int64, int8]] = (40, 41)  # tpyc: settled(40: int64) settled(41: int8)

    def __init__(self, n: int64) -> None:
        self.n = n


def take(x: int64, y: float32 = 2.5) -> int64:  # tpyc: settled(2.5: float32)
    return x


def mixed(t: tuple[int64, Any]) -> int64:
    return t[0]


def rows(x8: int8, u: int8 | int64) -> None:
    # typed slots: declaration, argument, field, union member
    y: int64 = 5  # tpyc: settled(5: int64)
    b = Box(6)  # tpyc: settled(6: int64)
    w: int8 | int64 = 17  # tpyc: settled(17: int64)
    print("r_typed", y, take(7), b.n, w, u)  # tpyc: settled(7: int64)
    # arithmetic and augmented assignment: the method that runs
    z = x8 + 1  # tpyc: settled(1: int8)
    z += 2  # tpyc: settled(2: int32)
    print("r_arith", z, y * 2.5)  # tpyc: settled(2.5: float)
    # an unannotated binding at its decided width; an unpacked tuple literal
    g = 3000000000  # tpyc: settled(3000000000: int) warning(/outside default int32 range/)
    a, n = (8, 9)  # tpyc: settled(8: int32) settled(9: int32)
    print("r_bind", g, a, n)
    # a builtin constructor's argument; a folded constant enters whole
    print("r_ctor", int64(10), int64(2 ** 40))  # tpyc: settled(10: int64)
    # a tuple at an Any element keeps its own types
    print("r_any", mixed((11, (12, 13))))  # tpyc: settled(11: int64) settled(12: int32) settled(13: int32)
    # the copy() intrinsic's tuple argument
    p = copy((14, b))  # tpyc: settled(14: int32)
    print("r_copy", p[0], p[1].n, Box.PAIR[0])


def main() -> None:
    rows(1, 2)
    part_compare.main()
    part_positions.main()
    part_stores.main()
    part_fixes.main()
    part_holes.main()
    part_defaults.main()
    part_lifecycle.main()
    part_overload.main()
    part_cast.main()


# module level: an entry stored into an empty list no cell decides takes the
# part the list's record resolves; a repeat's element keeps its own type
MOD = []
MOD.append(37)  # tpyc: settled(37: int64)
MOD.append(int64(1))
REP = [38] * 2  # tpyc: settled(38: int32) settled(2: int32)
main()
print("module", MOD, REP)
