# The holed twin of `Final[Final[int32]]`: refused as the spelled one is,
# before the `_` is deduced.
from typing import Final


class C:
    X: Final[Final[_]] = 10  # tpyc: error(/Final\[Final\[_\]\] is not supported/)


print(C.X)
