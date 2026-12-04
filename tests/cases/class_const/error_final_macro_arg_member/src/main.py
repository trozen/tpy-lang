# A member read (`C.K`) is no constant leaf, in a call macro's argument too.
from typing import Final

from shape_macro import is_binop


class C:
    K: Final = 1


X: Final = is_binop(C.K + 1)  # tpyc: error(/Final variable 'X' requires a compile-time constant initializer/)
print(X)
