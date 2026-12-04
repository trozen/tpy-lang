# native_field() rejects a `**` keyword unpacking in its bare spelling too,
# as the dotted one does (error_native_field_double_star_kwargs).
from tpy.extern import native, native_field
from tpy import int32


@native
class Vec2:
    x: int32 = native_field("m_x", **{"extra": True})  # tpyc: error(/takes exactly 1 positional string argument/)
