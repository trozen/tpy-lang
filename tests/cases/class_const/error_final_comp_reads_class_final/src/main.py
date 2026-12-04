# A comprehension in a class constant's macro argument resolves K past the
# class body, as CPython does: the module's plain variable K, no Final.
from typing import Final

from tpy import int32

from shape_macro import is_binop

K: int32 = 11


class C:
    K: Final[int32] = 2
    V: Final[int32] = is_binop([K for i in range(2)])  # tpyc: error(/'K' is not a Final constant/)


print(C.V)
