# A readonly pack forwarded into an imported plain pack is refused, as in one
# module: the callee's pack is mutable by declaration, whatever its body does.
# Rule: docs/LANGUAGE_FEATURES.md "Const method auto-inference".
from tpy import int32, readonly
from provider import Cell, size


def fwd(*xs: readonly[Cell]) -> int32:
    return size(*xs)  # tpyc: error(/Cannot pass readonly\[Cell\] as mutable Cell when unpacking into \*args/)


print(fwd(Cell(1), Cell(2)))
