# A readonly argument at an imported plain `*args` pack is refused, as in one
# module: the callee's pack is mutable by declaration, whatever its body does.
# Rule: docs/LANGUAGE_FEATURES.md "Const method auto-inference".
from tpy import int32, readonly
from provider import Cell, size


def one(c: readonly[Cell]) -> int32:
    return size(c)  # tpyc: error(/Cannot pass readonly\[Cell\] as mutable Cell in \*args element 0/)


def main() -> None:
    print(one(Cell(1)))


main()
