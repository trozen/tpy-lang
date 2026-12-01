# A whitespace-only @cpp_template binds no C++ either, on a method as on a
# free function: refused as the empty template is.
from tpy.extern import cpp_template
from tpy import int32


class Meter:
    n: int32

    def __init__(self) -> None:
        self.n = 1

    @cpp_template(" \t")
    def read(self) -> int32: ...  # tpyc: error(/@cpp_template requires the template text/)


print(Meter().read())
