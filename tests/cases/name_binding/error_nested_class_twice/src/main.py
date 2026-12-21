# A class body defining one nested class twice is refused at the second.
# Rule: docs/LANGUAGE_FEATURES.md, Module-level names: one definition.
class Outer:
    class In:
        def __init__(self) -> None:
            self.a = 1

    class In:  # tpyc: error(/Class 'In' defined twice in class 'Outer'/)
        def __init__(self) -> None:
            self.b = 2


def main() -> None:
    print(Outer.In().b)


main()
