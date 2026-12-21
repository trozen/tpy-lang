# A `try` whose `except` and `else` define names top-level `def`s define is
# refused at the earliest of those in the source, the handler's, across names.
# Rule: docs/LANGUAGE_FEATURES.md, Module-level names: one definition.
def pick() -> int:
    return 1


def other() -> int:
    return 1


try:
    n = 1
except ValueError:
    def other() -> int:  # tpyc: error(/'other' is already defined by a function on line 8/)
        return 2
else:
    def pick() -> int:
        return 3

    def other() -> int:
        return 3


def main() -> None:
    print(pick(), other(), n)


main()
