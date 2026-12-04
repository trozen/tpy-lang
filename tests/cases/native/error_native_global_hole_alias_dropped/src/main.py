# A native global binds a C/C++ global, so no value fills a `_` in its
# annotation, even where an alias drops the `_`.
from __future__ import annotations

from tpy import int32
from tpy.extern import native_global

type First[A, B] = A

G: First[int32, _] = native_global("g_val")  # tpyc: error(/'_' needs a value to deduce its type from, and a native global has none; write the type/)

print(G)
