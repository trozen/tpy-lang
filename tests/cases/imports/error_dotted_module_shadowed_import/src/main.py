# `tpy` rebound to a class by a later import hides the module `tpy.unsafe`.
import tpy.unsafe
from tpy import int32 as tpy, Ptr, Array

arr: Array[tpy, 2] = [tpy(1), tpy(2)]
p: Ptr[tpy] = tpy.unsafe.unsafe_ptr(arr)  # tpyc: error(/class 'tpy' has no attribute 'unsafe'/)
