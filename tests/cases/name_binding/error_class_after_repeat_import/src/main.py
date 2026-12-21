# A repeated import of one module waits for the import judgement, but no other
# name's: `class A(A)` is a second definition, refused before sema reads its base.
# Rule: docs/LANGUAGE_FEATURES.md, Module-level names: one definition.
import math
import math


class A:
    def val(self) -> int:
        return 2


class A(A):  # tpyc: error(/'A' is already defined by a class on line 8/)
    pass


def main() -> None:
    print(A().val(), math.floor(1.5))


main()
