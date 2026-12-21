# A `def` in a module-level block is a second definition even when its arm
# deletes it again: refused at the first block `def`, before the `del`.
# Rule: docs/LANGUAGE_FEATURES.md, Module-level names: one definition.
import sys


def f() -> int:
    return 17


match len(sys.argv):
    case 100:
        def f() -> int:  # tpyc: error(/'f' is already defined by a function on line 7/)
            return 1
        del f
    case _:
        def f() -> int:
            return 2


def main() -> None:
    print(f())


main()
