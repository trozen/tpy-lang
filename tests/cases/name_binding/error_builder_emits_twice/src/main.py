# Two builder calls declaring one name: the second is refused at its call.
# Rule: docs/LANGUAGE_FEATURES.md, Module-level names: one definition.
from _fixed_builder import Maker


def main() -> None:
    m = Maker()
    a = m.build()
    n = Maker()
    b = n.build()  # tpyc: error(/'make_value', which this call declares, is already defined by the call on line 8/)
    print(a, b)


main()
