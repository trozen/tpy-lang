# A builder call declaring a name a def in a module-level block defines is
# refused at the call.
# Rule: docs/LANGUAGE_FEATURES.md, Module-level names: one definition.
import sys

from tpy import int32
from _fixed_builder import Maker

if len(sys.argv) > 5:
    def make_value() -> int32:
        return 1


def main() -> None:
    m = Maker()
    v = m.build()  # tpyc: error(/'make_value', which this call declares, is already defined by a function on line 10/)
    print(v)


main()
