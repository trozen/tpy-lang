# The type `cpp_return_type=` names is looked up as an annotation's is: a name
# the module does not bind is refused, though the cast goes to the return type.
from tpy import int32
from tpy.extern import native


@native("nx::wide_count", cpp_return_type=uint64)
def wide_count() -> int32: ...  # tpyc: error(/'uint64' requires: from tpy import uint64/)


print(wide_count())
