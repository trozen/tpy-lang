# A mutable ClassVar is no constant a class Final may read.
# Restriction: LANGUAGE_FEATURES.md "Class-Level Final and ClassVar" (initializer reads).
from typing import ClassVar, Final


class C:
    V: ClassVar = 3
    X: Final = V + 1  # tpyc: error(/'V' is not a Final constant/)


print(C.X)
