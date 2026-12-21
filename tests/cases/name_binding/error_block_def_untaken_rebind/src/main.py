# A `def` in a module-level block stays a definition when a later binding of
# its name in the block may not run (an untaken `if`): refused at the `def`.
# Rule: docs/LANGUAGE_FEATURES.md, Module-level names: one definition.
import sys


def pick() -> int:
    return 17


def other() -> int:
    return 99


if len(sys.argv) < 100:
    def pick() -> int:  # tpyc: error(/'pick' is already defined by a function on line 7/)
        return 2
    if len(sys.argv) > 100:
        pick = other


def main() -> None:
    print(pick())


main()
