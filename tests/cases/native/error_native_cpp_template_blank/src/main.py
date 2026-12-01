# A whitespace-only `@native(cpp_template=...)` binds no C++: refused as its
# `@cpp_template` spelling is.
from tpy.extern import native
from tpy import int32


@native(cpp_template=" \t")
def value() -> int32: ...  # tpyc: error(/requires the template text/)


print(value())
