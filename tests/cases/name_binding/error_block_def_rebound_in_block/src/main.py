# A `def` in a module-level block that the block then rebinds (`pick = other`)
# stays a definition: refused at the block's `def`.
# Rule: docs/LANGUAGE_FEATURES.md, Module-level names: one definition.
import sys


def pick() -> int:
    return 17


def other() -> int:
    return 99


if len(sys.argv) < 100:
    def pick() -> int:  # tpyc: error(/'pick' is already defined by a function on line 7/)
        return 2
    pick = other


def main() -> None:
    print(pick())


main()
