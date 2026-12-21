# A builder macro's declaration named like a module definition is refused at
# the call that emits it.
# Rule: docs/LANGUAGE_FEATURES.md, Module-level names: one definition.
from tpy import int32
from _fixed_builder import Maker


def make_value() -> int32:
    return 1


def main() -> None:
    m = Maker()
    v = m.build()  # tpyc: error(/'make_value', which this call declares, is already defined by a function on line 8/)
    print(v)


main()
