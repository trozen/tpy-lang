# A module-level `del` of a name the module defines -- here in a module-level
# block -- is refused at the `del`: a definition binds its name for good.
# Rule: docs/LANGUAGE_FEATURES.md, Module-level names: one definition.
import sys


def pick() -> int:
    return 17


if len(sys.argv) < 100:
    print(pick())
    del pick  # tpyc: error(/'pick' is defined by a function on line 7; a module-level definition cannot be deleted/)
