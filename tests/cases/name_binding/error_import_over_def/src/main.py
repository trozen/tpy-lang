# An import of another object over a module's `def` is refused at the import.
# Rule: docs/LANGUAGE_FEATURES.md, Module-level names: one definition.
def sqrt(x: float) -> float:
    return x


from math import sqrt  # tpyc: error(/rebinds 'sqrt', which line 3 binds to its definition/)


def main() -> None:
    print(sqrt(4.0))


main()
