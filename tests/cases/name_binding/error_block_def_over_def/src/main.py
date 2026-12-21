# A `def` in a module-level block of a name a top-level `def` defines is a
# second definition, reported at the first arm that defines it.
# Rule: docs/LANGUAGE_FEATURES.md, Module-level names: one definition.
# The platform-override idiom waits for TODO.md "Conditional compilation of
# module definitions on build-time constants".
import sys


def pick() -> int:
    return 1


if len(sys.argv) > 5:
    def pick() -> int:  # tpyc: error(/'pick' is already defined by a function on line 9/)
        return 2
else:
    def pick() -> int:
        return 3


def main() -> None:
    print(pick())


main()
