# A Final in a module-level block reads only the Finals declared before it,
# in a call macro's argument too: CPython has not bound X yet when the
# block runs.
from typing import Final

from tpy import int32

from shape_macro import is_binop

if True:
    A: Final[int32] = is_binop(X + 1)  # tpyc: error(/Final variable 'A' requires a compile-time constant initializer; 'X' is bound only later in the module/)
X: Final[int32] = 2
print(A)
