# A class constant calling a name the class body binds to a nested class
# constructs that class, refused as its module-level twin is.
# Restriction: LANGUAGE_FEATURES.md "Class-Level Final and ClassVar" (initializer reads).
from typing import Final


class Inner:
    def __init__(self) -> None:
        pass


class C:
    class Inner:
        def __init__(self) -> None:
            pass

    X: Final = Inner()  # tpyc: error(/Final\[C.Inner\] is not supported/)


print(C.X)
