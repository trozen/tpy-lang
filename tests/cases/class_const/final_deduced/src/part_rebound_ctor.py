# A constant initializer's head reads the module's binding where the
# constant runs, by source order: a rebinding after it does not refuse it.
from typing import Final

from tpy import *
from tpy import int32

K: Final[int] = int32(2)  # tpyc: ok
int32 = 7  # tpyc: warning(/shadows the tpy type 'int32'/)
# A builtin no module statement binds.
F: Final[float] = float(2)  # tpyc: ok

from builtins import float as conv


def local_conv() -> int:
    # A nested def of the name without `global` binds a local only.
    def conv(x: float) -> int:
        return 1
    return 1


NESTED: Final = conv(2)  # tpyc: ok
# A walrus in an `assert` message runs only when the assertion fails, so
# the constant after it reads the import.
assert True, (conv := "oops")
ASSERTED: Final[float] = conv(3.75)  # tpyc: ok
# A walrus rebinding the head after the constant.
WALRUS: Final = conv(4)  # tpyc: ok
y = (conv := 7)

XS: Final = 3
# An import rebinding a module Final after the constant reading it.
KX: Final = XS  # tpyc: ok
from part_consts import STEP as XS

if True:
    BX: Final[int] = 1
    # A block Final reading an earlier Final of the same block; the block
    # Final's value is not readable yet (BUGS.md#block-final-value-dropped),
    # so compiling is the check.
    BK: Final[int] = BX + 1  # tpyc: ok

from part_consts import STEP as PX

if True:
    PX: Final[int] = 1
    # The same read where an import bound the name before the block.
    PK: Final[int] = PX + 1  # tpyc: ok


def main() -> None:
    print("rebound ctor:", K, int32)
    print("builtin head:", F)
    print("nested def:", NESTED, local_conv())
    print("walrus after:", WALRUS)
    print("assert message walrus:", ASSERTED)
    print("import after:", KX)
