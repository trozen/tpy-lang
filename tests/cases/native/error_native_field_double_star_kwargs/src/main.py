# native_field() rejects a `**` keyword unpacking, which would otherwise be
# dropped with the call (dotted spelling; the bare one shares the check).
import tpy.extern as ex
from tpy import int32


@ex.native
class Vec2:
    x: int32 = ex.native_field("m_x", **{"extra": True})  # tpyc: error(/takes exactly 1 positional string argument/)
