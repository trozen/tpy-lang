# A class constant's module-qualified head is the class body's earlier field
# of that name, not the module: refused (CPython raises AttributeError).
from typing import Final

from tpy import int32

import read_macros


class C:
    read_macros: int32 = 3
    X: Final[int32] = read_macros.is_binop(1)  # tpyc: error(/'read_macros' is not a Final constant; the class body binds 'read_macros' to a field/)


print(C.X)
