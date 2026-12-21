# A def named like the package a dotted import binds is a second definition.
import tpy.unsafe
from tpy import int32, Ptr, Array

def tpy() -> int32:  # tpyc: error(/'tpy' is already defined by 'import tpy.unsafe' on line 2/)
    return int32(1)

arr: Array[int32, 2] = [int32(1), int32(2)]
p: Ptr[int32] = tpy.unsafe.unsafe_ptr(arr)
