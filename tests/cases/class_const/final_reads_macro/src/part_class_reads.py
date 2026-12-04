# A class constant's module read through nested call macros: the macro
# argument reads the module's K, not the body's later one.
from typing import Final

from tpy import int32

from id_macro import same

K: Final = 1


class MacroWrapped:
    # Nested macro calls around the read: K is still the module's.
    READ: Final = same(same(same(same(same(same(K)))))) + 1  # tpyc: ok
    SPELLED: Final[int32] = same(same(same(K))) + 1  # tpyc: ok
    K: Final = 8


def main() -> None:
    print("module reads macro:", MacroWrapped.READ, MacroWrapped.SPELLED,
          MacroWrapped.K)
