# A constant's initializer through compile-time macros: a call macro's
# argument reads as the initializer does, a deferred class macro sees the
# class constants with their deduced types, and a call macro is the
# constant's head (`part_macro_head`, `part_class_reads`).
from typing import ClassVar, Final

from tpy import int32

from read_macros import is_binop, report
import part_class_reads
import part_macro_head
import part_module_head
import part_nested

A: Final = 2
# The macro's argument reads the earlier Final A, and literals of any type.
VIA_MACRO: Final[int32] = is_binop(A + 1)  # tpyc: ok
LITERALS: Final[int32] = is_binop("a" + "b") + is_binop([1, 2])  # tpyc: ok


class Scaled:
    F: Final = 4
    # A class constant's macro argument reads the earlier F of its body.
    G: Final[int32] = is_binop(F * A)  # tpyc: ok


@report
class Reported:  # tpyc: warning(/deferred class constants \[\('S', True\), \('M', False\)\]/)
    # Reads the earlier module Final A.
    S: Final = A + 6
    M: ClassVar = 3


def main() -> None:
    print("macro:", VIA_MACRO, LITERALS, Scaled.G)
    print("deferred macro:", Reported.S, Reported.M)
    part_nested.main()
    part_module_head.main()
    part_class_reads.main()
    part_macro_head.main()


main()
