# A second `def` of a module-level name is refused at the second.
# Rule: docs/LANGUAGE_FEATURES.md, Module-level names: one definition.
def main() -> None:
    print(1)


def main() -> None:  # tpyc: error(/'main' is already defined by a function on line 3/)
    print(2)


main()
