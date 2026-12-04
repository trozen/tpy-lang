# A property read (`C().v`, a getter call) is no constant leaf, in a call
# macro's argument too.
from typing import Final

from tpy import int32

from shape_macro import is_binop


class C:
    def __init__(self) -> None:
        pass

    @property
    def v(self) -> int32:
        return 5


X: Final[int32] = is_binop(C().v + 1)  # tpyc: error(/Final variable 'X' requires a compile-time constant initializer/)
print(X)
