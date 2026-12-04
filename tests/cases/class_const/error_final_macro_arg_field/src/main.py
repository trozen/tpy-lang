# An instance field read (`C().v`) is no constant leaf, in a call macro's
# argument too.
from typing import Final

from tpy import int32

from shape_macro import is_binop


class C:
    v: int32 = 1

    def __init__(self) -> None:
        pass


X: Final[int32] = is_binop(C().v + 1)  # tpyc: error(/Final variable 'X' requires a compile-time constant initializer/)
print(X)
