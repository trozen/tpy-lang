# A `def` in a module-level block over a top-level def is a second definition
# whatever `del` follows it: refused at the block's `def`, before that `del`.
# Rule: docs/LANGUAGE_FEATURES.md, Module-level names: one definition.
import sys


def pick() -> int:
    return 17


if len(sys.argv) < 100:
    def pick() -> int:  # tpyc: error(/'pick' is already defined by a function on line 7/)
        return 2
    if len(sys.argv) > 100:
        del pick


def main() -> None:
    print(pick())


main()
