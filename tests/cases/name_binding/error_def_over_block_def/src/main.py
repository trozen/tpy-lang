# A top-level `def` after a module-level block that defines the name is a
# second definition, refused at the top-level `def`.
# Rule: docs/LANGUAGE_FEATURES.md, Module-level names: one definition.
import sys

if len(sys.argv) > 5:
    def pick() -> int:
        return 2


def pick() -> int:  # tpyc: error(/'pick' is already defined by a function on line 7/)
    return 1


print(pick())
