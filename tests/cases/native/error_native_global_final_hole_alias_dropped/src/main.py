# A native global under `Final` binds a C/C++ global too: no value fills a
# `_` an alias drops from its annotation.
from __future__ import annotations

from typing import Final

from tpy import int32
from tpy.extern import native_global

type First[A, B] = A

F: Final[First[int32, _]] = native_global("f_val")  # tpyc: error(/'_' needs a value to deduce its type from, and a native global has none; write the type/)

print(F)
