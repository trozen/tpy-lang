# Error: a default reading a module variable that is not Final is refused
# (LANGUAGE_FEATURES "Default parameter and field values").
from tpy import int32

x: int32 = int32(5)

def foo(a: int32 = x) -> int32:  # tpyc: error(/Default parameter value reads 'x', which is not Final/)
    return a
