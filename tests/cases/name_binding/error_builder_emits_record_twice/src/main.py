# Two builder calls each emitting record `Made`: the second is refused at its
# call (the builder's helper function has a fresh name per call).
# Rule: docs/LANGUAGE_FEATURES.md, Module-level names: one definition.
from _fixed_builder import Maker


def main() -> None:
    m = Maker()
    a = m.build()
    n = Maker()
    b = n.build()  # tpyc: error(/'Made', which this call declares, is already defined by the call on line 9/)
    print(a, b)


main()
