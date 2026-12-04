# A module-qualified `native_field` binds a C++ member as the bare one does,
# so no value fills a `_` an alias drops from the field's annotation.
from __future__ import annotations

from typing import Final

import tpy.extern as ex
from tpy import int32
from tpy.extern import native

type First[A, B] = A


@native
class C:
    N: Final[First[int32, _]] = ex.native_field("N")  # tpyc: error(/'_' needs a value to deduce its type from, and a native field has none; write the type/)


print(C.N)
