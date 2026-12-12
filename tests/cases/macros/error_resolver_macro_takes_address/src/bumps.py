# A function that takes its argument by address.
from tpy import Ptr, int32
from tpy.extern import cpp_template, value_ptr_coercion


@value_ptr_coercion
@cpp_template("(*{0} += 1)")
def bump(p: Ptr[int32]) -> int32: ...
