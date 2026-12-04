# A Final initializer reads only literals and earlier Finals, a call macro's
# arguments included (not yet supported): the plain variable `x` is refused
# although the macro discards it.
from typing import Final

from tpy import int32

from shape_macro import is_binop

x = 7
K: Final[int32] = is_binop(x + 1)  # tpyc: error(/requires a compile-time constant initializer; 'x' is not a Final constant/)
print(K)
