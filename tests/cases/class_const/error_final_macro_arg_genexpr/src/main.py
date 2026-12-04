# A generator expression in a constant initializer reads as the initializer
# does: the plain variable x is refused inside it.
from typing import Final

from tpy import int32

from shape_macro import is_binop

x = 3
K: Final[int32] = is_binop(sum(y + x for y in range(2)) + 1)  # tpyc: error(/'x' is not a Final constant/)
print(K)
