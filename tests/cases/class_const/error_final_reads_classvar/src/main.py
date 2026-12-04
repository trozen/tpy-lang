# A mutable ClassVar is no constant a class Final may read, in a call
# macro's argument too (which the macro discards).
from typing import ClassVar, Final

from shape_macro import is_binop


class C:
    V: ClassVar = 3
    X: Final = is_binop(V + 1)  # tpyc: error(/'V' is not a Final constant/)


print(C.X)
