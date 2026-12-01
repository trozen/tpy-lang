# `@native(cpp_template=...)` is the template binding `@cpp_template(...)`
# spells, on a method and on a free function; a bare free `@native`
# re-exported through a module is reached as its own symbol.
__tpy__ = {"includes": ["native_types.hpp"]}
from tpy import int32
from tpy.extern import native, cpp_template
from reexport_lib import twice


@native
class Acc:
    v: int32

    @native(cpp_template="({self}.v + {0})")
    def plus(self, n: int32) -> int32: ...

    @cpp_template("({self}.v + {0})")
    def plus_old(self, n: int32) -> int32: ...


@native(cpp_template="({0} * 3)")
def thrice(n: int32) -> int32: ...


def main() -> None:
    a = Acc(4)
    print("alias: method", a.plus(1), a.plus_old(1))  # tpyc: ok
    print("alias: free", thrice(2))  # tpyc: ok
    print("alias: reexport", twice(5))  # tpyc: ok
