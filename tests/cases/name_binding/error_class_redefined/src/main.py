# A second `class` of a module-level name is refused at the second.
# Rule: docs/LANGUAGE_FEATURES.md, Module-level names: one definition.
class C:
    def __init__(self) -> None:
        self.a = 1


class C:  # tpyc: error(/'C' is already defined by a class on line 3/)
    def __init__(self) -> None:
        self.b = 2


def main() -> None:
    print(C().b)


main()
