# Generic bindings: an omitted argument passes the TPy signature's default,
# never the C++ one, whatever the type argument.
__tpy__ = {"includes": ["native_types.hpp"]}
from tpy import int32
from tpy.extern import native
import nbind


@native("nb::GBox")
class GBox[T]:
    def __init__(self, x: T, y: T = 2) -> None: ...
    def get(self) -> T: ...


@native("nb::GM")
class GM:
    def pick[T](self, x: T, k: int32 = 5) -> T: ...


class GBox1[W](GBox[W]):
    pass


class GBox2[V](GBox1[V]):
    pass


@native("nb::add3")
def add3[T](x: T, y: int32 = 5, z: int32 = 6) -> T: ...


@native("nb::joined")
def joined[T](x: T, y: T = "tpy") -> T: ...


def main() -> None:
    # A generic binding's default gap before a keyword argument.
    print("generic-gap", add3(1, z=5))  # tpyc: ok
    # A generic binding through the module-qualified spelling.
    print("generic-qualified", nbind.gadd(2))  # tpyc: ok
    # Same, the type argument inferred from a keyword argument.
    print("generic-kw", nbind.gadd(x=4))  # tpyc: ok
    # A generic method of a native class.
    print("generic-method", GM().pick(2))  # tpyc: ok
    # A generic native class's ctor, called directly and its type argument
    # inferred.
    print("generic-ctor", GBox[int32](3).get(), GBox(3).get())  # tpyc: ok
    # The ancestor's default of a ctor inherited over two generic levels.
    print("inherited-two-level", GBox2[int32](3).get())  # tpyc: ok
    # A default at a `T` bound to `str`.
    s = "ab"
    print("generic-str", joined(s))  # tpyc: ok
