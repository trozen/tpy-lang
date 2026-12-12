# ctx.first_param in a classmethod; a class constant's static string part
# read in its class body; a dropped argument; a macro_deps module named
# `str`.
from typing import Final

from tpy import int32

from tmac import first, first_name, is_static, str_of


class Holder:
    x: int32

    def __init__(self) -> None:
        self.x = 9


holder = Holder()

XC: Final[int32] = 3


class Consts:
    # a class constant's initializer reads the class's own `XC` (a str)
    # before the module's (an int32), as a static part
    XC: Final[str] = "abc"
    STATIC: Final[bool] = is_static(XC)  # tpyc: ok
# a dropped argument is never read as a constant (`holder` is not one)
DROPPED: Final = first(17, holder.x)  # tpyc: ok


class C:
    @classmethod
    def make(cls) -> str:
        # a classmethod's first parameter is `cls`
        return first_name()  # tpyc: ok


def main() -> None:
    print("classmethod", C.make())
    print("dropped argument", DROPPED)
    print("class constant", Consts.STATIC)
    # macro_deps("str") hides neither the macro's builtin form nor the
    # caller's own `str`
    print("dependency named str", str_of(7), str(8))  # tpyc: ok
