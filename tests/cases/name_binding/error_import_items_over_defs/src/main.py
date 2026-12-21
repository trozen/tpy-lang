# One import statement over two `def`s reports its first conflicting item.
# Rule: docs/LANGUAGE_FEATURES.md, Module-level names: one definition.
def a() -> int:
    return 1


def b() -> int:
    return 2


from math import ceil as b, floor as a  # tpyc: error(/rebinds 'b', which line 7 binds to its definition/)


def main() -> None:
    print("never")


main()
