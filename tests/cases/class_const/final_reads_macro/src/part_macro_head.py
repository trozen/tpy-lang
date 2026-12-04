# A call macro as a constant's head: the head reads the module's binding
# where the constant runs, by source order, so a rebinding of the macro's
# name after the constant does not refuse it.
from typing import Final

from tpy import *
from tpy import int32

import id_macro as h
from id_macro import same
from id_macro import same

# A constant's head bound by a star import and again by an explicit import
# of the same name, and by two identical imports, reads that one binding.
S: Final[int] = int32(3) + same(1)  # tpyc: ok
# A module-qualified head whose module name is rebound after the constant.
H: Final[int] = h.same(4)  # tpyc: ok
h = 7


class C:
    # A class constant reading a module name rebound after the class.
    J: Final[int] = same(5)  # tpyc: ok


same = 3

from id_macro import same as same_b

if True:
    # A block Final reading a name an import bound before the block, which
    # the block does not declare: the import is the binding read.
    QK: Final[int] = same_b(6)  # tpyc: ok


def main() -> None:
    print("star import:", S)
    print("rebound module:", H, h)
    print("rebound after class:", C.J, same)
