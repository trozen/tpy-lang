# Two module-level blocks each defining `f` are conditional definitions; a
# top-level import of `f` after them is the second definition, refused at the
# import, naming the block def it replaces.
# Rule: docs/LANGUAGE_FEATURES.md, Module-level names: one definition.
import sys

if len(sys.argv) > 5:
    def f() -> int:
        return 1

if len(sys.argv) > 3:
    n = 1
else:
    def f() -> int:
        return 2

from math import ceil as f  # tpyc: error(/rebinds 'f', which line 14 binds to its definition/)


def main() -> None:
    print("never")


main()
