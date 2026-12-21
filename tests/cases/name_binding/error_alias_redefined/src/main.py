# A second type alias of a module-level name is refused at the second.
# Rule: docs/LANGUAGE_FEATURES.md, Module-level names: one definition.
from tpy import int32

type Num = int32
type Num = str  # tpyc: error(/'Num' is already defined by a type alias on line 5/)


def main() -> None:
    x: Num = "s"
    print(x)


main()
