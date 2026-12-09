# A native class with no `__init__` is constructed from its fields: an
# omitted trailing field passes the TPy default, never the C++ member's.
__tpy__ = {"includes": ["native_types.hpp"]}
from tpy import int32
from tpy.extern import native


@native("nb::Agg")
class Agg:
    a: int32 = 7
    b: int32 = 8


def main() -> None:
    # Every omitted field is the TPy default: trailing, leading and all.
    x = Agg()  # tpyc: ok
    w = Agg(1)  # tpyc: ok
    z = Agg(b=3)  # tpyc: ok
    print("aggregate", x.a, x.b, w.a, w.b, z.a, z.b)
