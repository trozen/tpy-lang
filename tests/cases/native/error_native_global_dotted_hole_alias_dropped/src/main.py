# A native global spelled through its module (`ex.native_global`) gives no
# value to fill a `_` in its annotation, even where an alias drops the `_`:
# the hole check comes before the dotted spelling's own refusal
# (BUGS.md#dotted-native-global-unsupported).
from __future__ import annotations

from tpy import int32
import tpy.extern as ex

type First[A, B] = A

G: First[int32, _] = ex.native_global("g_val")  # tpyc: error(/'_' needs a value to deduce its type from, and a native global has none; write the type/)

print(G)
