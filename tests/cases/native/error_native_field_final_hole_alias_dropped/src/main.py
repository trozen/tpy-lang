# A native field binds a C++ member, so no value fills a `_` in its
# annotation, even under `Final` and where an alias drops the `_`.
from __future__ import annotations

from typing import Final

from tpy import int32
from tpy.extern import native, native_field

type First[A, B] = A


@native
class C:
    N: Final[First[int32, _]] = native_field("N")  # tpyc: error(/'_' needs a value to deduce its type from, and a native field has none; write the type/)


print(C.N)
