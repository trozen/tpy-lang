# An empty @cpp_template binds no C++ at all, so it is refused -- on a
# zero-argument def it would otherwise call an unrelated global of the
# same name.
from tpy.extern import cpp_template
from tpy import int32

@cpp_template("")
def value() -> int32: ...  # tpyc: error(/@cpp_template requires the template text/)


print(value())
